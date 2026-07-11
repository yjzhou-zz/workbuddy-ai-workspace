import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.db import SessionLocal
from src.workspace_service import (
    InvalidWorkspaceNameError,
    MemberAlreadyExistsError,
    MembershipRequiredError,
    OwnerPermissionRequiredError,
    UserNotFoundError,
    WorkspaceNotFoundError,
    WorkspaceServiceError,
    add_workspace_member,
    create_workspace,
    get_workspace_for_user,
    get_workspace_membership,
    list_users,
    list_workspace_members,
    list_workspaces_for_user,
)


st.title("Workspaces")

with SessionLocal() as session:
    users = list_users(session)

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
    current_user = next(user for user in users if user.id == selected_user_id)

    st.subheader(f"当前用户：{current_user.display_name}")
    st.write(f"用户 ID：{current_user.id}")

    with st.form("create_workspace_form", clear_on_submit=True):
        workspace_name = st.text_input("Workspace 名称")
        create_submitted = st.form_submit_button("Create Workspace")

    if create_submitted:
        try:
            created_workspace = create_workspace(
                session,
                workspace_name,
                selected_user_id,
            )
        except InvalidWorkspaceNameError:
            st.error("Workspace 名称不能为空。")
        except WorkspaceServiceError as error:
            st.error(str(error))
        except SQLAlchemyError:
            st.error("创建 Workspace 失败，请稍后重试。")
        else:
            st.session_state["current_workspace_id"] = created_workspace.id
            st.success(f"Workspace“{created_workspace.name}”创建成功。")

    workspaces = list_workspaces_for_user(session, selected_user_id)
    st.metric("已加入的 Workspace 数量", len(workspaces))

    if not workspaces:
        st.session_state["current_workspace_id"] = None
        st.info("当前用户尚未加入任何 Workspace。")
        st.stop()

    workspace_names = {workspace.id: workspace.name for workspace in workspaces}
    workspace_ids = list(workspace_names)
    current_workspace_id = st.session_state.get("current_workspace_id")

    # 用户切换后只保留新用户有权访问的 Workspace 选择。
    if current_workspace_id not in workspace_names:
        current_workspace_id = workspace_ids[0]

    selected_workspace_id = st.selectbox(
        "Current Workspace",
        options=workspace_ids,
        index=workspace_ids.index(current_workspace_id),
        format_func=workspace_names.__getitem__,
    )
    st.session_state["current_workspace_id"] = selected_workspace_id

    try:
        current_workspace = get_workspace_for_user(
            session,
            selected_workspace_id,
            selected_user_id,
        )
    except WorkspaceServiceError:
        st.session_state["current_workspace_id"] = None
        st.error("当前 Workspace 不存在或无权访问。")
        st.stop()

    membership = get_workspace_membership(
        session,
        current_workspace.id,
        selected_user_id,
    )

    st.divider()
    st.subheader("当前 Workspace")
    st.write(f"名称：{current_workspace.name}")
    st.write(f"Workspace ID：{current_workspace.id}")
    st.write(f"创建者：{current_workspace.creator.display_name}")
    st.write(f"创建时间：{current_workspace.created_at}")
    st.write(f"当前用户角色：{membership.role}")

    try:
        workspace_members = list_workspace_members(
            session,
            current_workspace.id,
            selected_user_id,
        )
    except WorkspaceNotFoundError:
        st.session_state["current_workspace_id"] = None
        st.error("当前 Workspace 不存在。")
        st.stop()
    except MembershipRequiredError:
        st.session_state["current_workspace_id"] = None
        st.error("当前用户无权查看该 Workspace 的成员。")
        st.stop()
    except WorkspaceServiceError:
        st.error("成员列表暂时无法加载。")
        st.stop()

    # Session 关闭前转为普通值，页面不持有 ORM 对象。
    member_rows = [
        {
            "成员": member.user.display_name,
            "角色": "Owner" if member.role == "owner" else "Member",
            "加入时间": member.joined_at,
        }
        for member in workspace_members
    ]

    st.divider()
    st.subheader("Workspace Members")
    st.dataframe(member_rows, hide_index=True, width="stretch")

    if membership.role == "owner":
        existing_member_ids = {
            workspace_member.user_id for workspace_member in workspace_members
        }
        candidate_users = [
            user for user in users if user.id not in existing_member_ids
        ]

        st.subheader("Add Member")
        if not candidate_users:
            st.info(
                "All demo users are already members of this Workspace."
            )
        else:
            candidate_names = {
                user.id: user.display_name for user in candidate_users
            }
            candidate_ids = list(candidate_names)
            selected_candidate_id = st.selectbox(
                "Demo User",
                options=candidate_ids,
                format_func=candidate_names.__getitem__,
            )

            if st.button("Add Member"):
                try:
                    added_membership = add_workspace_member(
                        session,
                        workspace_id=current_workspace.id,
                        owner_user_id=selected_user_id,
                        new_user_id=selected_candidate_id,
                    )
                except MemberAlreadyExistsError:
                    st.error("该用户已经是当前 Workspace 的成员。")
                except OwnerPermissionRequiredError:
                    st.error("只有 Owner 可以添加成员。")
                except MembershipRequiredError:
                    st.error("当前用户不是该 Workspace 的成员。")
                except UserNotFoundError:
                    st.error("选择的用户不存在。")
                except WorkspaceNotFoundError:
                    st.session_state["current_workspace_id"] = None
                    st.error("当前 Workspace 不存在。")
                except SQLAlchemyError:
                    st.error("添加成员失败，请稍后重试。")
                except WorkspaceServiceError:
                    st.error("无法添加成员，请刷新页面后重试。")
                else:
                    added_user_name = candidate_names[added_membership.user_id]
                    st.success(f"已添加成员：{added_user_name}。")
                    st.rerun()
