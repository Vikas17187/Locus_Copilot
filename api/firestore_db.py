"""
Google Cloud Firestore REST Adapter for Serverless Storage.
Uses dedicated FIREBASE_API_KEY only (no cross-service key fallback),
strict doc_id validation, URL encoding, and owner verification on delete.
"""

import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Dict, List

logger = logging.getLogger(__name__)

ENABLE_FIRESTORE = os.getenv("ENABLE_FIRESTORE", "").strip() == "1"
PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "").strip()
API_KEY = os.getenv("FIREBASE_API_KEY", "").strip()
BASE_URL = (
    f"https://firestore.googleapis.com/v1/projects/{urllib.parse.quote(PROJECT_ID, safe='')}/databases/(default)/documents"
    if PROJECT_ID
    else ""
)

_SAFE_DOC_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_JSON_STRING_FIELDS = {"weights"}


def _is_configured() -> bool:
    """Firestore REST calls are disabled by default (S5) unless ENABLE_FIRESTORE=1 is set explicitly."""
    return bool(ENABLE_FIRESTORE and PROJECT_ID and API_KEY and BASE_URL)


def _validate_doc_id(doc_id: str) -> str:
    cleaned = str(doc_id or "").strip()
    if not _SAFE_DOC_ID_RE.match(cleaned):
        return ""
    return urllib.parse.quote(cleaned, safe="")


def _dict_to_firestore_fields(data: dict) -> dict:
    """Convert standard python dict to Firestore REST fields format."""
    fields = {}
    for k, v in data.items():
        if v is None:
            fields[k] = {"nullValue": None}
        elif isinstance(v, bool):
            fields[k] = {"booleanValue": v}
        elif isinstance(v, int):
            fields[k] = {"integerValue": str(v)}
        elif isinstance(v, float):
            fields[k] = {"doubleValue": v}
        elif isinstance(v, str):
            fields[k] = {"stringValue": v}
        elif isinstance(v, dict):
            fields[k] = {"mapValue": {"fields": _dict_to_firestore_fields(v)}}
        elif isinstance(v, list):
            fields[k] = {"stringValue": json.dumps(v)}
        else:
            fields[k] = {"stringValue": str(v)}
    return fields


def _firestore_fields_to_dict(fields: dict) -> dict:
    """Convert Firestore REST fields back to standard python dict."""
    result = {}
    for k, v in fields.items():
        if "stringValue" in v:
            val = v["stringValue"]
            if k in _JSON_STRING_FIELDS and val and (val.startswith("{") or val.startswith("[")):
                try:
                    result[k] = json.loads(val)
                    continue
                except Exception:
                    pass
            result[k] = val
        elif "integerValue" in v:
            result[k] = int(v["integerValue"])
        elif "doubleValue" in v:
            result[k] = float(v["doubleValue"])
        elif "booleanValue" in v:
            result[k] = bool(v["booleanValue"])
        elif "nullValue" in v:
            result[k] = None
        elif "mapValue" in v:
            result[k] = _firestore_fields_to_dict(v["mapValue"].get("fields", {}))
        elif "arrayValue" in v:
            vals = v["arrayValue"].get("values", [])
            result[k] = [_firestore_fields_to_dict({"_": item}).get("_") for item in vals]
        elif "timestampValue" in v:
            result[k] = v["timestampValue"]
        else:
            result[k] = str(v)
    return result


def _run_user_query(collection: str, user_id: int, limit: int) -> List[Dict]:
    """Query Firestore server-side filtered by user_id to prevent cross-tenant reads."""
    if not _is_configured():
        return []
    safe_limit = max(1, min(int(limit), 200))
    url = f"{BASE_URL}:runQuery?key={urllib.parse.quote(API_KEY, safe='')}"
    payload = {
        "structuredQuery": {
            "from": [{"collectionId": collection}],
            "where": {
                "fieldFilter": {
                    "field": {"fieldPath": "user_id"},
                    "op": "EQUAL",
                    "value": {"integerValue": str(int(user_id))},
                }
            },
            "limit": safe_limit,
        }
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
            items = []
            for row in rows if isinstance(rows, list) else []:
                doc = row.get("document")
                if not doc:
                    continue
                parsed = _firestore_fields_to_dict(doc.get("fields", {}))
                parsed["id"] = doc.get("name", "").split("/")[-1]
                if str(parsed.get("user_id")) == str(user_id):
                    items.append(parsed)
            items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
            return items
    except Exception as e:
        logger.warning("Firestore query failed for %s: %s", collection, e)
        return []


# ==================== SEARCHES ====================

def firestore_save_search(
    user_id: int,
    locality_name: str,
    lat: float,
    lon: float,
    radius: float,
    business_type: str,
    weights: dict,
    result_count: int,
) -> bool:
    if not _is_configured():
        return False
    url = f"{BASE_URL}/searches?key={urllib.parse.quote(API_KEY, safe='')}"
    payload = {
        "fields": _dict_to_firestore_fields({
            "user_id": int(user_id),
            "locality_name": locality_name,
            "latitude": lat,
            "longitude": lon,
            "search_radius": radius,
            "business_type": business_type or "general",
            "weights": json.dumps(weights),
            "result_count": int(result_count),
            "created_at": datetime.now().isoformat(),
        })
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status in (200, 201)
    except Exception as e:
        logger.warning("Firestore save_search error: %s", e)
        return False


def firestore_get_user_searches(user_id: int, limit: int = 15) -> List[Dict]:
    return _run_user_query("searches", user_id, limit)


# ==================== FAVORITES ====================

def firestore_add_favorite(
    user_id: int,
    location_id: str,
    location_name: str,
    lat: float,
    lon: float,
    notes: str = "",
) -> bool:
    if not _is_configured():
        return False
    url = f"{BASE_URL}/favorites?key={urllib.parse.quote(API_KEY, safe='')}"
    payload = {
        "fields": _dict_to_firestore_fields({
            "user_id": int(user_id),
            "location_id": location_id,
            "location_name": location_name,
            "latitude": lat,
            "longitude": lon,
            "notes": notes,
            "created_at": datetime.now().isoformat(),
        })
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status in (200, 201)
    except Exception as e:
        logger.warning("Firestore add_favorite error: %s", e)
        return False


def firestore_get_user_favorites(user_id: int) -> List[Dict]:
    return _run_user_query("favorites", user_id, 50)


def firestore_remove_favorite(doc_id: str, user_id: int = None) -> bool:
    """Delete a Firestore favorite only after strict ID validation and owner verification."""
    if not _is_configured():
        return False
    safe_id = _validate_doc_id(doc_id)
    if not safe_id:
        logger.warning("Rejected unsafe Firestore favorite doc_id.")
        return False
    if user_id is None:
        logger.warning("Refused Firestore favorite delete without user_id ownership check.")
        return False

    doc_url = f"{BASE_URL}/favorites/{safe_id}?key={urllib.parse.quote(API_KEY, safe='')}"
    try:
        get_req = urllib.request.Request(doc_url, method="GET")
        with urllib.request.urlopen(get_req, timeout=5) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
        parsed = _firestore_fields_to_dict(doc.get("fields", {}))
        if str(parsed.get("user_id")) != str(user_id):
            logger.warning("Blocked cross-tenant Firestore favorite delete for doc %s", safe_id)
            return False

        del_req = urllib.request.Request(doc_url, method="DELETE")
        with urllib.request.urlopen(del_req, timeout=5) as resp:
            return resp.status in (200, 204)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            logger.warning("Firestore remove_favorite HTTP %s", e.code)
        return False
    except Exception as e:
        logger.warning("Firestore remove_favorite error: %s", e)
        return False


# ==================== PREFERENCES ====================

def firestore_save_preference(
    user_id: int,
    preference_name: str,
    weights: dict,
    business_type: str,
    search_radius: float,
    description: str = "",
) -> bool:
    if not _is_configured():
        return False
    url = f"{BASE_URL}/preferences?key={urllib.parse.quote(API_KEY, safe='')}"
    payload = {
        "fields": _dict_to_firestore_fields({
            "user_id": int(user_id),
            "preference_name": preference_name,
            "weights": json.dumps(weights),
            "business_type": business_type or "general",
            "search_radius": search_radius,
            "description": description,
            "created_at": datetime.now().isoformat(),
        })
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status in (200, 201)
    except Exception as e:
        logger.warning("Firestore save_preference error: %s", e)
        return False


def firestore_get_user_preferences(user_id: int) -> List[Dict]:
    return _run_user_query("preferences", user_id, 30)


# ==================== CONTACT MESSAGES ====================

def firestore_save_contact_message(name: str, email: str, subject: str, message: str) -> bool:
    """Save a contact message to the 'contact_messages' Firestore collection."""
    if not _is_configured():
        return False
    url = f"{BASE_URL}/contact_messages?key={urllib.parse.quote(API_KEY, safe='')}"
    payload = {
        "fields": _dict_to_firestore_fields({
            "name": name,
            "email": email,
            "subject": subject or "",
            "message": message,
            "created_at": datetime.now().isoformat(),
        })
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status in (200, 201)
    except Exception as e:
        logger.warning("Firestore save_contact_message error: %s", e)
        return False


def firestore_get_contact_messages(limit: int = 50) -> List[Dict]:
    """Retrieve recent contact messages from Firestore (admin callers only)."""
    if not _is_configured():
        return []
    safe_limit = max(1, min(int(limit), 200))
    url = f"{BASE_URL}/contact_messages?key={urllib.parse.quote(API_KEY, safe='')}&pageSize={safe_limit}"
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            docs = data.get("documents", [])
            messages = []
            for doc in docs:
                parsed = _firestore_fields_to_dict(doc.get("fields", {}))
                parsed["id"] = doc.get("name", "").split("/")[-1]
                messages.append(parsed)
            messages.sort(key=lambda x: x.get("created_at", ""), reverse=True)
            return messages
    except Exception as e:
        logger.warning("Firestore get_contact_messages error: %s", e)
        return []
