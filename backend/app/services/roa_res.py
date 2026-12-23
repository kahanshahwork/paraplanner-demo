"""
Loads the record of advice kit: the writer of further advice to a client who already
holds a Statement of Advice. It arrives assembled from the Worker, exactly as the SoA
kit does, and is never rebuilt locally. Callers go through run_gateway.
"""
from functools import lru_cache

from app.services.res_client import fetch_res

RES_NAME = "roa"


@lru_cache(maxsize=1)
def roa_system_prompt() -> str:
    return fetch_res(RES_NAME)
