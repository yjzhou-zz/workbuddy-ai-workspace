import streamlit as st

from src.db import SessionLocal, engine, initialize_database, seed_demo_users


st.set_page_config(
    page_title="Team AI Workspace",
    page_icon="🤝",
    layout="wide",
)


# 应用启动时创建表并幂等写入演示用户。
initialize_database(engine)
with SessionLocal() as session:
    seed_demo_users(session)


st.title("Team AI Workspace")
st.caption("阶段 1：Workspace 与成员协作基础。")
st.info("请从左侧导航进入 Workspaces 页面切换当前用户并查看 Workspace。")
