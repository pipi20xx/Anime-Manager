import json
import re
import httpx
import logging
from typing import Dict, Any, Optional
from datetime import datetime
from sqlmodel import select, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert as pg_insert
from .models import TmdbDeepMeta, MediaTitleIndex, RefGenre, RefCompany, RefKeyword
from .database import TmdbFullDB
from config_manager import ConfigManager
from .sytmdb_name import push_patch_name

logger = logging.getLogger(__name__)

# 日文假名字母（排除 ・(U+30FB)、ー(U+30FC)、゠(U+30A0) 等符号，避免中文译名误判）
_KANA_RE = re.compile(r"[\u3041-\u3096\u30a1-\u30fa\u30fd-\u30ff\uff66-\uff9d]")


def has_japanese_kana(text: Any) -> bool:
    return bool(text) and bool(_KANA_RE.search(str(text)))


# ===== 标题语言粗判 =====
# 口径与「标题语言」筛选一致：ja=含假名；zh=含汉字且不含假名；en=全 ASCII 且含英文字母。
_HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_ASCII_RE = re.compile(r"^[\x00-\x7f]*$")
_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")

# 各目标语言对应的候选地区默认优先级
LANG_REGION_ORDER: Dict[str, list] = {
    "zh": ["CN", "SG", "HK", "TW"],
    "en": ["US", "GB", "AU", "CA", "NZ"],
    "ja": ["JP"],
}


def detect_title_lang(text: Any) -> str:
    """返回 ja / zh / en / other。纯汉字无假名的日语标题会被判为 zh（固有限制）。"""
    if not text:
        return "other"
    s = str(text).strip()
    if not s:
        return "other"
    if has_japanese_kana(s):
        return "ja"
    if _HAN_RE.search(s):
        return "zh"
    if _ASCII_RE.match(s) and _ASCII_LETTER_RE.search(s):
        return "en"
    return "other"


def _lang_code(lang: Any) -> str:
    return (str(lang or "")).strip().lower()


def _lang_matches(code: Any, target: str) -> bool:
    """zh-CN / zh-TW 归入 zh，en-US 归入 en。"""
    c = _lang_code(code)
    t = _lang_code(target)
    if not c or not t:
        return False
    return c == t or c.split("-")[0] == t


# ===== 繁 → 简 转换 =====
# 优先使用 OpenCC（若环境已安装 opencc / opencc-python-reimplemented）；
# 否则回退到项目已内置的 zhconv（同样是繁→简，纯 Python，无需额外依赖）。
_opencc_converters: Dict[str, Any] = {}
_opencc_checked = {"done": False, "available": False}


def to_simplified(text: Any, mode: str = "t2s") -> Any:
    if not text:
        return text
    s = str(text)
    if not _opencc_checked["done"]:
        try:
            import opencc  # noqa: F401
            _opencc_checked["available"] = True
        except Exception:
            _opencc_checked["available"] = False
        _opencc_checked["done"] = True
    if _opencc_checked["available"]:
        try:
            from opencc import OpenCC
            cfg = mode if mode in ("t2s", "tw2s", "hk2s") else "t2s"
            conv = _opencc_converters.get(cfg)
            if conv is None:
                conv = OpenCC(cfg)
                _opencc_converters[cfg] = conv
            return conv.convert(s)
        except Exception as e:
            logger.warning(f"[繁简转换] OpenCC 失败，回退 zhconv: {e}")
    try:
        import zhconv
        return zhconv.convert(s, "zh-cn")
    except Exception:
        return s

class TmdbFullIngestor:
    """
    专门负责 TMDB 全量数据的：抓取 -> 格式化(脱水) -> 写入数据库
    """

    @staticmethod
    async def process(tmdb_id: str, media_type: str, api_key: str, proxy: Optional[str] = None) -> bool:
        """核心入口：完成从抓取到入库的全过程"""
        raw_data = await TmdbFullIngestor.fetch_raw(tmdb_id, media_type, api_key, proxy)
        if not raw_data:
            return False
        return await TmdbFullIngestor.save_to_db(raw_data, media_type)

    @staticmethod
    async def fetch_raw(tmdb_id: str, media_type: str, api_key: str, proxy: Optional[str] = None) -> Optional[Dict]:
        """[第一步] 远程抓取满血版原始 JSON（语言/附加字段/超时来自 tmdb_full 配置）"""
        fetch_cfg = (ConfigManager.get_tmdb_full_config() or {}).get("fetch", {}) or {}
        language = (fetch_cfg.get("language") or "zh-CN").strip() or "zh-CN"
        append = fetch_cfg.get("append_to_response") or ["alternative_titles", "keywords", "translations", "credits"]
        if isinstance(append, (list, tuple)):
            append = ",".join(str(a).strip() for a in append if str(a).strip())
        append = str(append)
        # translations 是「地区顺序取标题/简介」的前提，强制保留
        if "translations" not in [p.strip() for p in append.split(",")]:
            append = (append + ",translations").strip(",")
        try:
            timeout = float(fetch_cfg.get("timeout_seconds") or 20)
        except (TypeError, ValueError):
            timeout = 20.0

        async with httpx.AsyncClient(timeout=timeout, proxy=proxy) as client:
            url = f"https://api.themoviedb.org/3/{media_type}/{tmdb_id}"
            params = {
                "api_key": api_key,
                "language": language,
                "append_to_response": append,
            }
            try:
                resp = await client.get(url, params=params)
                return resp.json() if resp.status_code == 200 else None
            except Exception as e:
                logger.error(f"抓取 {media_type}/{tmdb_id} 失败: {e}")
                return None

    @staticmethod
    def pick_preferred_title_by_lang(
        tmdb_data: Dict[str, Any],
        media_type: str,
        target_lang: str = "zh",
        region_order: Optional[list] = None,
        strict_lang: bool = False,
    ) -> Optional[str]:
        """按「目标语言 + 地区优先级」挑一个标题（用于自愈 / 新记录防误锁）。

        - strict_lang=True：候选必须真的命中目标语言才采用（「到目标语言为止」）。
          来源：原始名（original_language 命中）→ translations(iso_639_1 命中，按 region_order 排序)
          → alternative_titles（按目标语言地区集合兜底）。
        - strict_lang=False：宽松，与原「日语锁定名自愈」完全一致——
          原始名（zh 保留 CN 原产判定）+ 按地区槽位取标题；zh/en 跳过假名候选（允许中文槽位里的英文），ja 要求含假名。
        - 找不到 → 返回 None（调用方保留原锁定名）。
        """
        target = _lang_code(target_lang) or "zh"
        order = [str(r).strip().upper() for r in (region_order or []) if str(r).strip()]
        if not order:
            order = list(LANG_REGION_ORDER.get(target, []))

        translations = tmdb_data.get("translations", {}).get("translations", []) or []
        orig_title = tmdb_data.get("original_title") if media_type == "movie" else tmdb_data.get("original_name")
        orig_lang = _lang_code(tmdb_data.get("original_language"))

        if strict_lang:
            candidates = []
            if orig_title and _lang_matches(orig_lang, target):
                candidates.append(str(orig_title).strip())

            # translations：语言命中 + 地区优先级排序
            lang_hits = []
            for tr in translations:
                if not _lang_matches(tr.get("iso_639_1"), target):
                    continue
                d = tr.get("data", {}) or {}
                t = d.get("title") or d.get("name")
                if not t:
                    continue
                region = str(tr.get("iso_3166_1") or "").strip().upper()
                pos = order.index(region) if region in order else len(order)
                lang_hits.append((pos, str(t).strip(), region))
            lang_hits.sort(key=lambda x: (x[0], x[1]))
            candidates.extend(t for _, t, _ in lang_hits)

            # 兜底：alternative_titles 无语言字段，按目标语言的地区集合过滤
            alt_regions = set(order)
            if target == "zh":
                alt_regions |= {"MY"}
            alt_list = tmdb_data.get("alternative_titles", {}).get("titles") \
                or tmdb_data.get("alternative_titles", {}).get("results") or []
            for a in alt_list:
                t = a.get("title") or a.get("name")
                if not t:
                    continue
                region = str(a.get("iso_3166_1") or "").strip().upper()
                if region and region not in alt_regions:
                    continue
                candidates.append(str(t).strip())

            for c in candidates:
                s = str(c).strip()
                if s and detect_title_lang(s) == target:
                    return s
            return None

        # 宽松：与原「日语锁定名自愈」一致——原始名 + 按地区槽位取标题（不按语言过滤）
        title_dict: Dict[str, str] = {}
        for tr in translations:
            iso = tr.get("iso_3166_1")
            d = tr.get("data", {}) or {}
            t = d.get("title") or d.get("name")
            if t and iso and iso not in title_dict:
                title_dict[str(iso)] = str(t).strip()

        candidates = []
        if orig_title and _lang_matches(orig_lang, target):
            if target != "zh":
                candidates.append(str(orig_title).strip())
            else:
                _tcfg = (ConfigManager.get_tmdb_full_config() or {}).get("title", {}) or {}
                prefer_orig = _tcfg.get("prefer_original_when_cn_zh", True)
                countries = tmdb_data.get("origin_country") \
                    or [c.get("iso_3166_1") for c in tmdb_data.get("production_countries", []) or []]
                if prefer_orig and "CN" in (countries or []):
                    candidates.append(str(orig_title).strip())
        for reg in order:
            if title_dict.get(reg):
                candidates.append(title_dict[reg])

        for c in candidates:
            s = str(c).strip()
            if not s:
                continue
            if target == "ja":
                if has_japanese_kana(s):
                    return s
            elif not has_japanese_kana(s):
                return s
        return None

    @staticmethod
    async def save_to_db(tmdb_data: Dict[str, Any], media_type: str) -> bool:
        """[第二步] 格式化脱水并原子化入库"""
        tmdb_id = str(tmdb_data.get('id'))
        
        # 1. 深度属性提取 (华语优先逻辑)
        translations = tmdb_data.get('translations', {}).get('translations', [])
        title_dict = {}    # 暂存各地区标题
        overview_dict = {} # 暂存各地区简介
        
        for tr in translations:
            iso = tr.get('iso_3166_1')
            data = tr.get('data', {})
            t = data.get('title') or data.get('name')
            ov = data.get('overview')
            if t: title_dict[iso] = t
            if ov: overview_dict[iso] = ov
        
        orig_title = tmdb_data.get('original_title') if media_type == 'movie' else tmdb_data.get('original_name')
        countries = tmdb_data.get('origin_country') or [c.get('iso_3166_1') for c in tmdb_data.get('production_countries', [])]
        orig_lang = tmdb_data.get('original_language', 'unknown')
        
        # 读取 TMDB 完整数据配置（抓取后处理：标题/简介/锁定/自愈）
        _cfg = ConfigManager.get_tmdb_full_config() or {}
        title_cfg = _cfg.get("title", {}) or {}
        overview_cfg = _cfg.get("overview", {}) or {}
        heal_cfg = _cfg.get("self_heal", {}) or {}
        heal_target = _lang_code(heal_cfg.get("target_lang")) or "zh"
        heal_trigger = _lang_code(heal_cfg.get("trigger")) or "ja"   # ja=仅日语 | non_target=任何非目标语言
        heal_region_order = heal_cfg.get("region_order") or None
        heal_strict = bool(heal_cfg.get("strict_lang", False))
        # 锁定名称时同步写回 SY1024（SYTMDB）patch-name；失败不中断入库
        push_name_enabled = bool(title_cfg.get("push_name_to_sytmdb"))
        sytmdb_host = ""
        sytmdb_token = ""
        if push_name_enabled:
            _root_cfg = ConfigManager.get_config() or {}
            sytmdb_host = (_root_cfg.get("sytmdb_host") or "").strip()
            sytmdb_token = (_root_cfg.get("sytmdb_token") or "").strip()
            push_name_enabled = bool(sytmdb_host)
        simp_cfg = _cfg.get("simplified", {}) or {}
        simp_on = bool(simp_cfg.get("enabled"))
        simp_mode = simp_cfg.get("mode") or "t2s"
        # 繁简转换：只作用于锁定名称 custom_title；不改 title/索引/简介/full_data
        conv_locked = (lambda s: to_simplified(s, simp_mode)) if simp_on else (lambda s: s)

        # 标题：按配置的地区顺序 + 兜底（default=TMDB title/name，original=原始名）
        title_candidates = []
        if title_cfg.get("prefer_original_when_cn_zh", True) and "CN" in (countries or []) and orig_lang == "zh" and orig_title:
            title_candidates.append(orig_title)
        for reg in (title_cfg.get("region_order") or []):
            title_candidates.append(title_dict.get(str(reg).strip().upper()))
        for fb in (title_cfg.get("fallback") or []):
            if fb == "default":
                title_candidates.append(tmdb_data.get("title") or tmdb_data.get("name"))
            elif fb == "original":
                title_candidates.append(orig_title)
        main_title = next((str(t).strip() for t in title_candidates if t and str(t).strip()), "") \
            or (tmdb_data.get("title") or tmdb_data.get("name") or "")

        # 简介：按配置的地区顺序 + 兜底 default
        main_overview = ""
        for reg in (overview_cfg.get("region_order") or []):
            key = str(reg).strip().upper()
            if overview_dict.get(key):
                main_overview = overview_dict[key]
                break
        if not main_overview:
            main_overview = tmdb_data.get("overview")
        
        first_date = tmdb_data.get('release_date') if media_type == 'movie' else tmdb_data.get('first_air_date')
        last_date = tmdb_data.get('last_air_date') if media_type == 'tv' else None
        year = first_date[:4] if first_date and len(first_date) >= 4 else None
        
        genre_ids = list(dict.fromkeys(int(g['id']) for g in tmdb_data.get('genres', []) if g.get('id')))
        company_ids = list(dict.fromkeys(int(c['id']) for c in tmdb_data.get('production_companies', []) if c.get('id')))

        kw_raw = tmdb_data.get('keywords', {})
        kw_list = kw_raw.get('keywords') or kw_raw.get('results') or []
        keyword_ids = list(dict.fromkeys(int(k['id']) for k in kw_list if k.get('id')))
        
        # 2. 标题索引脱水 (区分优先级)
        title_map = {}
        if main_title: title_map[main_title] = "primary"
        if orig_title: title_map[orig_title] = "original"

        for tr in tmdb_data.get('translations', {}).get('translations', []):
            t = tr.get('data', {}).get('title') or tr.get('data', {}).get('name')
            if t and t not in title_map: title_map[t] = "translation"

        alt_list = tmdb_data.get('alternative_titles', {}).get('titles') or tmdb_data.get('alternative_titles', {}).get('results') or []
        for a in alt_list:
            t = a.get('title') or a.get('name')
            if t and t not in title_map: title_map[t] = "alias"

        # 3. 物理入库事务
        async with await TmdbFullDB.get_session() as session:
            try:
                # 先查一下现存记录，主要为了检查 custom_title
                existing = await session.get(TmdbDeepMeta, (tmdb_id, media_type))
                
                # A. 准备主表数据
                deep_meta = TmdbDeepMeta(
                    tmdb_id=tmdb_id, media_type=media_type, title=main_title,
                    original_title=orig_title, origin_country=list(countries or []),
                    original_language=orig_lang, 
                    first_air_date=str(first_date) if first_date else "",
                    last_air_date=str(last_date) if last_date else None, 
                    poster_path=tmdb_data.get('poster_path'),
                    overview=main_overview, # 使用处理后的最佳中文简介
                    genre_ids=genre_ids,
                    company_ids=company_ids, keyword_ids=keyword_ids,
                    alias_pool=alt_list,
                    title_pool=list(title_map.keys()),
                    full_data=tmdb_data,
                    is_custom=True, # 默认开启锁定
                    updated_at=datetime.now()
                )
                
                # [CORE LOGIC] 名称锁定 / 自愈（受 tmdb_full.title.lock_on_ingest 与 self_heal.enabled 控制）
                lock_on_ingest = title_cfg.get("lock_on_ingest", True)
                self_heal_enabled = heal_cfg.get("enabled", True)
                push_name = None
                if existing and existing.custom_title and lock_on_ingest:
                    locked = existing.custom_title
                    final_locked = locked
                    # 锁定名语言自愈：按 target_lang + trigger 决定是否重选目标语言标题
                    if self_heal_enabled:
                        cur_lang = detect_title_lang(locked)
                        need_heal = cur_lang != heal_target and (
                            heal_trigger == "non_target" or (heal_trigger == "ja" and cur_lang == "ja")
                        )
                        if need_heal:
                            healed = TmdbFullIngestor.pick_preferred_title_by_lang(
                                tmdb_data, media_type, target_lang=heal_target, region_order=heal_region_order,
                                strict_lang=heal_strict
                            )
                            if healed and healed != locked:
                                final_locked = healed
                    # 日语为主（含假名）时不做繁简转换，避免日文汉字被误改
                    stored = final_locked if has_japanese_kana(final_locked) else conv_locked(final_locked)
                    heal_changed = final_locked != locked
                    conv_changed = stored != final_locked
                    if heal_changed or conv_changed:
                        tag = "名称自愈+繁简" if (heal_changed and conv_changed) else ("名称自愈" if heal_changed else "繁简转换")
                        logger.info(f"[{tag}] {media_type}/{tmdb_id}: {locked!r} -> {stored!r}")
                    deep_meta.custom_title = stored
                    deep_meta.is_custom = True
                    if push_name_enabled and stored and stored != locked:
                        push_name = stored
                else:
                    # 新记录 / 未开启锁定 / 无固定名：按目标语言重算初始锁定名。
                    initial_locked = main_title
                    if self_heal_enabled:
                        cur_lang = detect_title_lang(initial_locked)
                        need_prefer = (not initial_locked) or (
                            cur_lang != heal_target and (
                                heal_trigger == "non_target" or (heal_trigger == "ja" and cur_lang == "ja")
                            )
                        )
                        if need_prefer:
                            preferred = TmdbFullIngestor.pick_preferred_title_by_lang(
                                tmdb_data, media_type, target_lang=heal_target, region_order=heal_region_order,
                                strict_lang=heal_strict
                            )
                            if preferred and preferred != initial_locked:
                                initial_locked = preferred
                    # 日语为主（含假名）时不做繁简转换，避免日文汉字被误改
                    stored = initial_locked if has_japanese_kana(initial_locked) else conv_locked(initial_locked)
                    if stored != initial_locked:
                        logger.info(f"[繁简转换] {media_type}/{tmdb_id}: {initial_locked!r} -> {stored!r}")
                    deep_meta.custom_title = stored
                    deep_meta.is_custom = bool(lock_on_ingest)
                    if push_name_enabled and lock_on_ingest and stored:
                        push_name = stored
                
                await session.merge(deep_meta)
                
                # B. 索引表更新 (MediaTitleIndex)：先清空再单条批量插入
                await session.execute(delete(MediaTitleIndex).where(
                    MediaTitleIndex.tmdb_id == tmdb_id, MediaTitleIndex.media_type == media_type
                ))
                if title_map:
                    await session.execute(pg_insert(MediaTitleIndex.__table__).values([
                        {"title": t, "year": year, "tmdb_id": tmdb_id, "media_type": media_type, "source": src}
                        for t, src in title_map.items()
                    ]))

                # C. 参考表维护：单条批量 Upsert (ON CONFLICT DO UPDATE)
                ref_batches = (
                    (RefGenre, [{"id": g['id'], "name_zh": g['name'], "name_en": ""} for g in tmdb_data.get('genres', []) if g.get('id')]),
                    (RefCompany, [{"id": c['id'], "name": c['name'], "country": c.get('origin_country', '')} for c in tmdb_data.get('production_companies', []) if c.get('id')]),
                    (RefKeyword, [{"id": k['id'], "name_en": k['name']} for k in kw_list if k.get('id')]),
                )
                for model, rows in ref_batches:
                    if not rows: continue
                    # TMDB 源数据可能含重复 id，不去重会让 ON CONFLICT 同行生效两次而报错
                    rows = list({r["id"]: r for r in rows}.values())
                    stmt = pg_insert(model.__table__).values(rows)
                    update_cols = {c.name: stmt.excluded[c.name] for c in model.__table__.columns if c.name != "id"}
                    await session.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=update_cols))

                await session.commit()
                if push_name:
                    await push_patch_name(sytmdb_host, sytmdb_token, tmdb_id, media_type, push_name)
                logger.info(f"成功保存 {media_type}/{tmdb_id} 到数据库。")
                return True
            except IntegrityError:
                await session.rollback()
                logger.warning(f"数据已存在 (并发冲突)，跳过保存: {media_type}/{tmdb_id}")
                return True
            except Exception as e:
                await session.rollback()
                logger.error(f"{media_type}/{tmdb_id} 数据库事务失败: {e}")
                return False
