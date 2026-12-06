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

logger = logging.getLogger(__name__)

# 日文假名（平假名/片假名/半角片假名）；含假名视为「日语锁定名」
_KANA_RE = re.compile(r"[\u3040-\u30ff\uff66-\uff9d]")


def has_japanese_kana(text: Any) -> bool:
    return bool(text) and bool(_KANA_RE.search(str(text)))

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
        """[第一步] 远程抓取满血版原始 JSON"""
        async with httpx.AsyncClient(timeout=20, proxy=proxy) as client:
            url = f"https://api.themoviedb.org/3/{media_type}/{tmdb_id}"
            params = {
                "api_key": api_key,
                "language": "zh-CN",
                "append_to_response": "alternative_titles,keywords,translations,credits"
            }
            try:
                resp = await client.get(url, params=params)
                return resp.json() if resp.status_code == 200 else None
            except Exception as e:
                logger.error(f"抓取 {media_type}/{tmdb_id} 失败: {e}")
                return None

    @staticmethod
    def pick_preferred_title(tmdb_data: Dict[str, Any], media_type: str, avoid_kana: bool = False) -> Optional[str]:
        """从 TMDB 原始数据里挑一个最佳标题。

        avoid_kana=True 时只返回「不含日文假名」的候选（用于修复被锁成日语的名称）：
          中文(CN/SG/HK/TW) > 英文(iso_639_1=en 或 US/GB) > TMDB 当前 title/name > original_title
        找不到合适候选时返回 None（调用方应保留原值）。
        """
        translations = tmdb_data.get("translations", {}).get("translations", []) or []
        title_dict: Dict[str, str] = {}
        english: list = []
        for tr in translations:
            iso = tr.get("iso_3166_1")
            lang = (tr.get("iso_639_1") or "").lower()
            d = tr.get("data", {}) or {}
            t = d.get("title") or d.get("name")
            if not t:
                continue
            if iso and iso not in title_dict:
                title_dict[iso] = t
            if lang == "en":
                english.append(t)

        orig_title = tmdb_data.get("original_title") if media_type == "movie" else tmdb_data.get("original_name")
        countries = tmdb_data.get("origin_country") or [c.get("iso_3166_1") for c in tmdb_data.get("production_countries", []) or []]
        orig_lang = tmdb_data.get("original_language", "unknown")

        candidates = []
        if "CN" in (countries or []) and orig_lang == "zh" and orig_title:
            candidates.append(orig_title)
        candidates += [
            title_dict.get("CN"), title_dict.get("SG"), title_dict.get("HK"), title_dict.get("TW"),
            *english,
            title_dict.get("US"), title_dict.get("GB"),
            tmdb_data.get("title"), tmdb_data.get("name"),
            orig_title,
        ]

        seen = set()
        for c in candidates:
            if not c:
                continue
            s = str(c).strip()
            if not s or s in seen:
                continue
            seen.add(s)
            if avoid_kana and has_japanese_kana(s):
                continue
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
        
        # [特殊判断] 如果原产地是中国大陆且原始语言是中文，优先使用原始名称（通常是简体中文）
        if "CN" in countries and orig_lang == "zh" and orig_title:
            main_title = orig_title
        else:
            # 优先级：简中 > 新加坡 > 香港 > 台湾 > 默认 > 原始
            main_title = title_dict.get('CN') or title_dict.get('SG') or \
                         title_dict.get('HK') or title_dict.get('TW') or \
                         tmdb_data.get('title') or tmdb_data.get('name')
        
        main_overview = overview_dict.get('CN') or overview_dict.get('SG') or \
                        overview_dict.get('HK') or overview_dict.get('TW') or \
                        tmdb_data.get('overview')
        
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
                
                # [CORE LOGIC] 永久名称锁定（含「日语锁定名」自愈）
                if existing and existing.custom_title:
                    locked = existing.custom_title
                    # 自愈：锁定名含日文假名（多见于早期数据不完整时误锁日语原名）→
                    # 用本次最新数据重选一个非假名标题（中/英/中英混）；选不到则保留原值。
                    if has_japanese_kana(locked):
                        healed = TmdbFullIngestor.pick_preferred_title(tmdb_data, media_type, avoid_kana=True)
                        if healed and not has_japanese_kana(healed):
                            deep_meta.custom_title = healed
                            if healed != locked:
                                logger.info(f"[名称自愈] {media_type}/{tmdb_id}: {locked!r} -> {healed!r}")
                        else:
                            deep_meta.custom_title = locked
                    else:
                        deep_meta.custom_title = locked
                    deep_meta.is_custom = True
                else:
                    # 全新记录（或无固定名）：优先固化一个「非假名」标题（中/英/中英混），
                    # 避免早期数据不完整时把日语原名直接锁死；确实只有日语才退回 main_title。
                    initial_locked = TmdbFullIngestor.pick_preferred_title(tmdb_data, media_type, avoid_kana=True) or main_title
                    deep_meta.custom_title = initial_locked
                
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
