import streamlit as st
from sqlalchemy import select

from src.db import SessionLocal
from src.models import User
from src.workspace_service import list_workspaces_for_user


st.title("Workspaces")

with SessionLocal() as session:
    users = list(session.scalars(select(User).order_by(User.id)))

    if not users:
        st.error("未找到演示用户，请先从首页初始化应用。")
        st.stop()

    user_names = {user.id: user.display_name for user in users}
    user_ids = list(user_names)
    current_user_id = st.session_state.get("current_user_id")
    if current_user_id not in user_names:
        current_user_id = user_ids[0]

    selected_user_id = st.sidebar.selectbox(
        "Current User",
        options=user_ids,
        index=user_ids.index(current_user_id),
        format_func=user_names.__getitem__,
    )
    st.session_state["current_user_id"] = selected_user_id

    # 用户切换后始终按 ID 重新读取用户，不在 session_state 保存 ORM 对象。
    current_user = session.get(User, selected_user_id)
    workspaces = list_workspaces_for_user(session, selected_user_id)

    st.subheader(f"当前用户：{current_user.display_name}")
    st.write(f"用户 ID：{current_user.id}")
    st.metric("已加入的 Workspace 数量", len(workspaces))

    if not workspaces:
        st.info("当前用户尚未加入任何 Workspace。")
    else:
        for workspace in workspaces:
            with st.container(border=True):
                st.subheader(workspace.name)
                st.write(f"Workspace ID：{workspace.id}")
                st.write(f"创建时间：{workspace.created_at}")
