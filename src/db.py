from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from src.models import Base, User


PROJECT_ROOT = Path(__file__).resolve().parent.parent
STORAGE_DIR = PROJECT_ROOT / "storage"
DATABASE_PATH = STORAGE_DIR / "team_workspace.db"
DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"
DEMO_USER_NAMES = ("张三", "李四")


def create_engine_for_url(database_url: str) -> Engine:
    return create_engine(database_url)


# 运行数据库只在首次连接时创建；导入模块不会生成数据库文件。
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
engine = create_engine_for_url(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def initialize_database(database_engine: Engine) -> None:
    Base.metadata.create_all(database_engine)


def seed_demo_users(session: Session) -> None:
    existing_names = set(
        session.scalars(
            select(User.display_name).where(
                User.display_name.in_(DEMO_USER_NAMES),
            )
        )
    )

    # 演示用户按显示名称幂等写入，避免应用重启后产生重复数据。
    for display_name in DEMO_USER_NAMES:
        if display_name not in existing_names:
            session.add(User(display_name=display_name))

    session.commit()
