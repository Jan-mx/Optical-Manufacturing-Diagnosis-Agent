import os
from functools import lru_cache

from sqlalchemy import URL, create_engine


@lru_cache
def database():
    return create_engine(URL.create("postgresql+psycopg", username=os.environ["KB_USER"],
                         password=os.environ["KB_PASSWORD"], host="postgres", database="omda_knowledge"),
                         pool_pre_ping=True, hide_parameters=True,
                         connect_args={"connect_timeout": 3, "options": "-c statement_timeout=15000"})


def space():
    return (os.getenv("KB_EMBED_MODEL", "BAAI/bge-m3"), int(os.getenv("KB_DIM", "1024")),
            os.getenv("KB_EMBED_URL", "").strip())
