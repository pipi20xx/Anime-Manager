from fastapi import APIRouter, HTTPException, Query
from typing import List, Dict, Any, Optional
from sqlmodel import select, func, col

from models import FilterRule, QualityProfile, Subscription, FeedItem, Feed, AnibtGroupCache
from database import db
from logger import log_audit
from rss_core.field_options import get_static_options
from rss_core.rule_presets import get_rule_presets
from recognition_engine.builtin_group_loader import BuiltinGroupLoader

router = APIRouter(tags=["洗版规则管理"])

# ==========================================
# 0. 字段选项 & 预设
# ==========================================

@router.get("/priority/field-options", summary="获取洗版规则字段的规范值选项")
async def get_field_options():
    """
    封闭字段返回识别端归一化的规范值 (与 tag_extractor 输出同源),
    team 为开放字段，合并三部分（去重，AniBT 站点组优先）：
    1) AniBT 字幕组目录缓存（仅当配置了 AniBT 站点源时才按需拉取，绝不写死/常驻）；
    2) 内置制作组字典；3) 已识别 feed_items 按频次聚合。

    额外返回 team_anibt：属于 AniBT 站点目录的组名列表，供前端在选项后标注「(anibt)」。
    """
    options = get_static_options()

    # 仅当存在 AniBT 站点源（provider='anibt'）时才去拉取字幕组目录：
    # 没有 AniBT 源就不访问 anibt.net，避免无谓的外网请求（非写死、非常驻）。
    async with db.session_scope():
        has_anibt_source = await db.first(
            Feed, select(Feed).where(Feed.provider == "anibt").limit(1)
        ) is not None

    if has_anibt_source:
        # ensure_groups 自带 7 天 TTL：未过期直接读缓存，过期才真正请求 anibt.net；
        # 失败时沿用旧缓存，不影响下拉可用性。
        try:
            from anibt.group_catalog import ensure_groups
            await ensure_groups()
        except Exception:  # noqa: BLE001
            pass

    builtin_groups = sorted(BuiltinGroupLoader.get_builtin_groups())

    async with db.session_scope():
        stmt = (
            select(FeedItem.team, func.count(col(FeedItem.id)))
            .where(col(FeedItem.team).is_not(None))
            .group_by(col(FeedItem.team))
            .order_by(func.count(col(FeedItem.id)).desc())
            .limit(100)
        )
        rows = (await db.execute(stmt)).all()
        anibt_rows = await db.all(AnibtGroupCache)

    aggregated = [r[0] for r in rows if r[0]]
    # AniBT 组按发布数倒序（与字幕组目录一致），便于常用组靠前
    anibt_rows_sorted = sorted(anibt_rows, key=lambda r: -(r.total_releases or 0))
    anibt_names = [r.name for r in anibt_rows_sorted if r.name]

    seen = set()
    anibt_dedup = []
    for name in anibt_names:
        if name not in seen:
            seen.add(name)
            anibt_dedup.append(name)

    team_options = list(anibt_dedup)
    for name in builtin_groups + aggregated:
        if name and name not in seen:
            seen.add(name)
            team_options.append(name)

    options["team"] = team_options
    # 供前端区分并标注「(anibt)」；值本身仍为纯组名，保证匹配不受影响
    options["team_anibt"] = anibt_dedup
    return options

@router.get("/priority/rule-presets", summary="获取内置基础规则预设")
async def get_rule_presets_api():
    return get_rule_presets()

# ==========================================
# 1. 基础规则 (FilterRule) 管理
# ==========================================

@router.get("/priority/rules", response_model=List[FilterRule], summary="获取所有基础规则")
async def get_filter_rules():
    async with db.session_scope():
        stmt = select(FilterRule).order_by(FilterRule.id.desc())
        return await db.all(FilterRule, stmt)

@router.post("/priority/rules", summary="保存/更新基础规则")
async def save_filter_rule(rule: FilterRule):
    async with db.session_scope():
        # 检查名字是否和其他规则冲突
        stmt = select(FilterRule).where(FilterRule.name == rule.name)
        if rule.id:
            stmt = stmt.where(FilterRule.id != rule.id)
        if await db.first(FilterRule, stmt):
            raise HTTPException(status_code=400, detail=f"规则名称 '{rule.name}' 已存在")

        if rule.id:
            # 更新
            db_rule = await db.get(FilterRule, rule.id)
            if not db_rule:
                raise HTTPException(status_code=404, detail="规则不存在")
            
            update_data = rule.model_dump(exclude={"id", "created_at"}, exclude_unset=True)
            for key, value in update_data.items():
                setattr(db_rule, key, value)
                
            saved = await db.save(db_rule)
            log_audit("洗版规则", "更新规则", f"更新了基础规则: {rule.name}")
        else:
            # 新建
            rule.id = None
            saved = await db.save(rule)
            log_audit("洗版规则", "新建规则", f"新建了基础规则: {rule.name}")
            
        return saved

@router.delete("/priority/rules/{rule_id}", summary="删除基础规则")
async def delete_filter_rule(rule_id: int):
    async with db.session_scope():
        rule = await db.get(FilterRule, rule_id)
        if not rule:
            raise HTTPException(status_code=404, detail="规则不存在")
            
        # 检查是否有 Profile 正在使用此规则
        # 这需要遍历所有 Profile 的 JSON 字段，略显复杂，这里做简单的全量检查
        stmt = select(QualityProfile)
        profiles = await db.all(QualityProfile, stmt)
        
        used_in = []
        for p in profiles:
            if p.rules_config:
                for r in p.rules_config:
                    if str(r.get("rule_id")) == str(rule_id):
                        used_in.append(p.name)
                        break
        
        if used_in:
            raise HTTPException(status_code=400, detail=f"无法删除：该规则正被策略 [{', '.join(used_in)}] 使用中")

        await db.delete(rule)
        log_audit("洗版规则", "删除规则", f"删除了基础规则: {rule.name}")
        return {"success": True}

# ==========================================
# 2. 策略组装 (QualityProfile) 管理
# ==========================================

@router.get("/priority/profiles", response_model=List[QualityProfile], summary="获取所有洗版策略")
async def get_quality_profiles():
    async with db.session_scope():
        stmt = select(QualityProfile).order_by(QualityProfile.id.desc())
        return await db.all(QualityProfile, stmt)

@router.post("/priority/profiles", summary="保存/更新洗版策略")
async def save_quality_profile(profile: QualityProfile):
    async with db.session_scope():
        # 检查名称重复
        stmt = select(QualityProfile).where(QualityProfile.name == profile.name)
        if profile.id:
            stmt = stmt.where(QualityProfile.id != profile.id)
        if await db.first(QualityProfile, stmt):
            raise HTTPException(status_code=400, detail=f"策略名称 '{profile.name}' 已存在")

        # 简单的校验 rules_config 格式
        if not isinstance(profile.rules_config, list):
             raise HTTPException(status_code=400, detail="规则配置必须是列表")

        # 数值字段归一化: 前端 number 输入框可能传字符串, INTEGER 列/分值计算都要求 int
        try:
            profile.cutoff_score = int(profile.cutoff_score or 0)
        except (TypeError, ValueError):
            profile.cutoff_score = 0
        for r in profile.rules_config or []:
            try:
                r["score"] = int(r.get("score") or 0)
            except (TypeError, ValueError):
                r["score"] = 0

        if profile.id:
            # 更新
            db_profile = await db.get(QualityProfile, profile.id)
            if not db_profile:
                raise HTTPException(status_code=404, detail="策略不存在")
            
            update_data = profile.model_dump(exclude={"id", "created_at"}, exclude_unset=True)
            for key, value in update_data.items():
                setattr(db_profile, key, value)
                
            saved = await db.save(db_profile)
            log_audit("洗版规则", "更新策略", f"更新了洗版策略: {profile.name}")
        else:
            # 新建
            profile.id = None
            saved = await db.save(profile)
            log_audit("洗版规则", "新建策略", f"新建了洗版策略: {profile.name}")
        
        return saved

@router.delete("/priority/profiles/{profile_id}", summary="删除洗版策略")
async def delete_quality_profile(profile_id: int):
    async with db.session_scope():
        profile = await db.get(QualityProfile, profile_id)
        if not profile:
            raise HTTPException(status_code=404, detail="策略不存在")
            
        # 检查是否有订阅正在使用
        stmt = select(Subscription).where(Subscription.quality_profile_id == profile_id)
        if await db.first(Subscription, stmt):
            raise HTTPException(status_code=400, detail="无法删除：仍有订阅正在使用此策略")

        await db.delete(profile)
        log_audit("洗版规则", "删除策略", f"删除了洗版策略: {profile.name}")
        return {"success": True}
