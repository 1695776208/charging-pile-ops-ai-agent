-- =============================================================================
-- 充电桩运维管理 AI Agent 平台 - PostgreSQL 15+ 初始化脚本
-- 严格对齐技术方案第六章（24张核心业务与AI表 + 5张系统管理扩展表）及 2.3 索引设计
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE IF NOT EXISTS role (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    role_code VARCHAR(64) UNIQUE NOT NULL,
    role_name VARCHAR(128) NOT NULL,
    data_scope VARCHAR(32) NOT NULL DEFAULT 'personal', -- personal/station/project/platform
    description VARCHAR(255),
    is_system BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS role_permission (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    role_id UUID NOT NULL REFERENCES role(id) ON DELETE CASCADE,
    menu_id UUID,
    permission_code VARCHAR(128) NOT NULL,
    created_at TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_role_permission_role_id ON role_permission(role_id);

CREATE TABLE IF NOT EXISTS project (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    project_code VARCHAR(64) UNIQUE NOT NULL,
    project_name VARCHAR(128) NOT NULL,
    region VARCHAR(64) DEFAULT '华东区',
    manager_name VARCHAR(64) DEFAULT '',
    manager_phone VARCHAR(32) DEFAULT '',
    status VARCHAR(32) DEFAULT 'active',
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS station (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    project_id UUID NOT NULL REFERENCES project(id),
    station_code VARCHAR(64) UNIQUE NOT NULL,
    station_name VARCHAR(128) NOT NULL,
    address VARCHAR(255) DEFAULT '',
    latitude DOUBLE PRECISION DEFAULT 31.2304,
    longitude DOUBLE PRECISION DEFAULT 121.4737,
    terrain_type VARCHAR(32) DEFAULT '城区平地',
    pile_count INT DEFAULT 0,
    gun_count INT DEFAULT 0,
    extinguisher_status VARCHAR(16) DEFAULT '有',
    extinguisher_items JSONB DEFAULT '[]'::jsonb,
    camera_dome_count INT DEFAULT 0,
    camera_bullet_count INT DEFAULT 0,
    camera_password VARCHAR(128) DEFAULT '',
    storage_capacity_kwh DOUBLE PRECISION DEFAULT 500.0,
    status VARCHAR(32) DEFAULT 'online',
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_station_project_id ON station(project_id);

CREATE TABLE IF NOT EXISTS "user" (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    username VARCHAR(64) UNIQUE NOT NULL,
    real_name VARCHAR(64) DEFAULT '',
    phone VARCHAR(32) UNIQUE NOT NULL,
    email VARCHAR(128),
    password_hash VARCHAR(255) DEFAULT '',
    wechat_openid VARCHAR(128) UNIQUE,
    avatar_url VARCHAR(255),
    project_id UUID REFERENCES project(id),
    station_id UUID REFERENCES station(id),
    role_id UUID REFERENCES role(id),
    is_active BOOLEAN DEFAULT TRUE,
    approval_status VARCHAR(32) DEFAULT 'approved',
    skills JSONB DEFAULT '[]'::jsonb,
    shift_status VARCHAR(32) DEFAULT 'on_duty',
    last_login_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS charging_pile (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    project_id UUID NOT NULL REFERENCES project(id),
    station_id UUID NOT NULL REFERENCES station(id),
    asset_code VARCHAR(64) UNIQUE NOT NULL,
    pile_name VARCHAR(128) NOT NULL,
    pile_type VARCHAR(32) DEFAULT '直流快充桩',
    rated_power_kw DOUBLE PRECISION DEFAULT 120.0,
    gun_count INT DEFAULT 2,
    manufacturer VARCHAR(64) DEFAULT '',
    model_no VARCHAR(64) DEFAULT '',
    status VARCHAR(32) DEFAULT 'online',
    last_maintain_date DATE,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_charging_pile_station_id ON charging_pile(station_id);

CREATE TABLE IF NOT EXISTS work_order (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    order_no VARCHAR(64) UNIQUE NOT NULL,
    order_name VARCHAR(128) NOT NULL,
    order_type VARCHAR(32) NOT NULL, -- 巡视/特巡/消缺/设备检查/其他
    project_id UUID NOT NULL REFERENCES project(id),
    station_id UUID NOT NULL REFERENCES station(id),
    station_ids JSONB DEFAULT '[]'::jsonb,
    status VARCHAR(32) NOT NULL DEFAULT '待接单', -- 待接单/待完成/已完成/已取消/已退回
    time_status VARCHAR(32) NOT NULL DEFAULT '正常', -- 正常/紧急/逾期
    inspector_id UUID REFERENCES "user"(id),
    inspect_start_date DATE NOT NULL,
    inspect_end_date DATE NOT NULL,
    inspect_frequency VARCHAR(16) DEFAULT '日', -- 月/周/日
    inspect_cycle_count INT DEFAULT 1,
    inspect_count INT DEFAULT 1,
    remark TEXT,
    reject_reason VARCHAR(255),
    cancel_reason VARCHAR(255),
    rule_version VARCHAR(32) DEFAULT 'v1.0.0',
    source_fault_id UUID,
    created_by UUID REFERENCES "user"(id),
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_work_order_status_time ON work_order(status, time_status);
CREATE INDEX IF NOT EXISTS ix_work_order_created_at ON work_order(created_at DESC);

CREATE TABLE IF NOT EXISTS work_order_subtask (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    work_order_id UUID NOT NULL REFERENCES work_order(id) ON DELETE CASCADE,
    station_id UUID NOT NULL REFERENCES station(id),
    assignee_id UUID REFERENCES "user"(id),
    sequence INT DEFAULT 1,
    plan_date DATE NOT NULL,
    status VARCHAR(32) DEFAULT '待完成',
    is_locked BOOLEAN DEFAULT FALSE,
    completed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_subtask_work_order_id ON work_order_subtask(work_order_id);
CREATE INDEX IF NOT EXISTS ix_subtask_assignee_plan ON work_order_subtask(assignee_id, plan_date);

CREATE TABLE IF NOT EXISTS inspection_record (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    subtask_id UUID NOT NULL REFERENCES work_order_subtask(id) ON DELETE CASCADE,
    work_order_id UUID REFERENCES work_order(id),
    inspector_id UUID REFERENCES "user"(id),
    checkin_location VARCHAR(255),
    checkin_lat DOUBLE PRECISION,
    checkin_lng DOUBLE PRECISION,
    checkin_time TIMESTAMP,
    checkout_location VARCHAR(255),
    checkout_lat DOUBLE PRECISION,
    checkout_lng DOUBLE PRECISION,
    checkout_time TIMESTAMP,
    content JSONB DEFAULT '{}'::jsonb,
    remark VARCHAR(200),
    images JSONB DEFAULT '[]'::jsonb,
    abnormal_count INT DEFAULT 0,
    status VARCHAR(32) DEFAULT '已完成',
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS inspection_item (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    record_id UUID NOT NULL REFERENCES inspection_record(id) ON DELETE CASCADE,
    category VARCHAR(64) DEFAULT '常规巡检',
    item_name VARCHAR(128) NOT NULL,
    check_result VARCHAR(16) DEFAULT '正常',
    remark VARCHAR(200),
    images JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS fault_report (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    fault_no VARCHAR(64) UNIQUE NOT NULL,
    project_id UUID REFERENCES project(id),
    station_id UUID NOT NULL REFERENCES station(id),
    pile_id UUID REFERENCES charging_pile(id),
    pile_asset_code VARCHAR(64) DEFAULT '',
    reporter_id UUID REFERENCES "user"(id),
    fault_level VARCHAR(16) NOT NULL DEFAULT '一般', -- 一般/严重/危急
    fault_category VARCHAR(64) DEFAULT '充电模块故障',
    description TEXT DEFAULT '',
    images JSONB DEFAULT '[]'::jsonb,
    status VARCHAR(32) NOT NULL DEFAULT '待核查', -- 待上报/待核查/核查通过/核查驳回
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_fault_report_status_level ON fault_report(status, fault_level);

CREATE TABLE IF NOT EXISTS fault_verification (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    fault_id UUID NOT NULL REFERENCES fault_report(id) ON DELETE CASCADE,
    verifier_id UUID REFERENCES "user"(id),
    verify_status VARCHAR(32) NOT NULL,
    verify_level VARCHAR(16) NOT NULL,
    verify_desc TEXT DEFAULT '',
    images JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS asset_ledger (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    ledger_type VARCHAR(32) DEFAULT 'station',
    project_id UUID NOT NULL REFERENCES project(id),
    station_id UUID NOT NULL REFERENCES station(id),
    pile_id UUID REFERENCES charging_pile(id),
    asset_code VARCHAR(64) NOT NULL,
    asset_name VARCHAR(128) NOT NULL,
    gun_count INT DEFAULT 0,
    extinguisher_status VARCHAR(16) DEFAULT '有',
    extinguisher_details JSONB DEFAULT '[]'::jsonb,
    camera_dome_count INT DEFAULT 0,
    camera_bullet_count INT DEFAULT 0,
    camera_password VARCHAR(128) DEFAULT '',
    extra_attrs JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS message (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES "user"(id),
    msg_type VARCHAR(64) NOT NULL,
    title VARCHAR(128) NOT NULL,
    content TEXT NOT NULL,
    work_order_id UUID REFERENCES work_order(id),
    detail_payload JSONB DEFAULT '{}'::jsonb,
    is_read BOOLEAN DEFAULT FALSE,
    read_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_message_user_unread ON message(user_id, is_read);

CREATE TABLE IF NOT EXISTS notification (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    channel VARCHAR(32) NOT NULL,
    recipient VARCHAR(255) NOT NULL,
    title VARCHAR(255) NOT NULL,
    content TEXT NOT NULL,
    status VARCHAR(32) DEFAULT 'sent',
    error_msg TEXT,
    sent_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS statistics_daily (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    stat_date DATE NOT NULL,
    project_id UUID REFERENCES project(id),
    station_id UUID REFERENCES station(id),
    total_orders INT DEFAULT 0,
    pending_orders INT DEFAULT 0,
    completed_orders INT DEFAULT 0,
    overdue_orders INT DEFAULT 0,
    completion_rate DOUBLE PRECISION DEFAULT 0,
    overdue_rate DOUBLE PRECISION DEFAULT 0,
    fault_total INT DEFAULT 0,
    fault_verified INT DEFAULT 0,
    energy_charge_kwh DOUBLE PRECISION DEFAULT 0,
    energy_discharge_kwh DOUBLE PRECISION DEFAULT 0,
    order_type_breakdown JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ai_agent_task (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_type VARCHAR(64) DEFAULT 'maintenance_workflow',
    tenant_id VARCHAR(64) DEFAULT 'default-tenant',
    project_id UUID,
    station_id UUID,
    schedule_date VARCHAR(32) DEFAULT '',
    time_window VARCHAR(64) DEFAULT '08:00-18:00',
    status VARCHAR(32) DEFAULT 'created',
    current_node VARCHAR(64) DEFAULT 'created',
    progress INT DEFAULT 0,
    rule_version VARCHAR(32) DEFAULT 'v1.0.0',
    replan_count INT DEFAULT 0,
    input_payload JSONB DEFAULT '{}'::jsonb,
    state_snapshot JSONB DEFAULT '{}'::jsonb,
    candidate_plans JSONB DEFAULT '[]'::jsonb,
    scored_plans JSONB DEFAULT '[]'::jsonb,
    selected_plan JSONB,
    plan_explanation TEXT,
    confirmation JSONB,
    dispatch_result JSONB,
    report_text TEXT,
    created_by UUID,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ai_agent_trace (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_id UUID NOT NULL REFERENCES ai_agent_task(id) ON DELETE CASCADE,
    node_name VARCHAR(64) NOT NULL,
    agent_name VARCHAR(64) DEFAULT 'orchestrator',
    status VARCHAR(32) DEFAULT 'completed',
    duration_ms INT DEFAULT 0,
    model_name VARCHAR(64) DEFAULT 'deterministic-solver',
    prompt_tokens INT DEFAULT 0,
    completion_tokens INT DEFAULT 0,
    input_summary JSONB DEFAULT '{}'::jsonb,
    output_summary JSONB DEFAULT '{}'::jsonb,
    error_msg TEXT,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ai_prompt_template (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    template_code VARCHAR(64) UNIQUE NOT NULL,
    template_name VARCHAR(128) NOT NULL,
    agent_name VARCHAR(64) NOT NULL,
    version VARCHAR(32) DEFAULT 'v1.0',
    system_prompt TEXT NOT NULL,
    user_prompt_template TEXT NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ai_knowledge_base (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    doc_code VARCHAR(64) UNIQUE NOT NULL,
    title VARCHAR(255) NOT NULL,
    category VARCHAR(64) DEFAULT 'SOP知识库',
    file_type VARCHAR(32) DEFAULT 'md',
    file_url VARCHAR(255),
    content_text TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    chunks_json JSONB DEFAULT '[]'::jsonb,
    dept_scope VARCHAR(64) DEFAULT 'all',
    project_id UUID,
    allowed_roles JSONB DEFAULT '[]'::jsonb,
    version VARCHAR(32) DEFAULT 'v1.0',
    uploaded_by UUID,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ai_report (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    report_no VARCHAR(64) UNIQUE NOT NULL,
    title VARCHAR(255) NOT NULL,
    report_type VARCHAR(32) NOT NULL, -- daily/weekly/monthly/instant
    project_id UUID,
    station_id UUID,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    content JSONB DEFAULT '{}'::jsonb,
    markdown_text TEXT DEFAULT '',
    file_url VARCHAR(255),
    push_channels JSONB DEFAULT '[]'::jsonb,
    status VARCHAR(32) DEFAULT 'completed',
    created_by UUID,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ai_exception_event (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_id UUID,
    event_type VARCHAR(64) NOT NULL,
    severity VARCHAR(16) DEFAULT 'high',
    source VARCHAR(64) DEFAULT 'monitor',
    station_id UUID,
    work_order_id UUID,
    description TEXT DEFAULT '',
    impact_analysis JSONB DEFAULT '{}'::jsonb,
    replan_triggered BOOLEAN DEFAULT FALSE,
    status VARCHAR(32) DEFAULT 'open',
    created_at TIMESTAMP DEFAULT now(),
    resolved_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ai_feedback (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    task_id UUID,
    report_id UUID,
    knowledge_id UUID,
    user_id UUID,
    rating INT DEFAULT 5,
    accuracy_score DOUBLE PRECISION DEFAULT 1.0,
    comment TEXT DEFAULT '',
    human_correction JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS operation_log (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    log_type VARCHAR(32) DEFAULT 'operation',
    module VARCHAR(64) NOT NULL,
    action VARCHAR(128) NOT NULL,
    operator_id UUID,
    operator_name VARCHAR(64) DEFAULT 'system',
    target_id VARCHAR(64),
    detail JSONB DEFAULT '{}'::jsonb,
    ip_address VARCHAR(64) DEFAULT '127.0.0.1',
    status VARCHAR(32) DEFAULT 'success',
    created_at TIMESTAMP DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_operation_log_type_created ON operation_log(log_type, created_at DESC);

CREATE TABLE IF NOT EXISTS sys_menu (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    parent_id UUID,
    menu_name VARCHAR(64) NOT NULL,
    permission_code VARCHAR(128) UNIQUE NOT NULL,
    route_path VARCHAR(128),
    menu_type VARCHAR(16) DEFAULT 'menu',
    sort_order INT DEFAULT 0,
    is_visible BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sys_dict (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    dict_type VARCHAR(64) NOT NULL,
    dict_label VARCHAR(64) NOT NULL,
    dict_value VARCHAR(64) NOT NULL,
    sort_order INT DEFAULT 0,
    remark VARCHAR(255),
    is_active BOOLEAN DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS sys_param (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    param_key VARCHAR(64) UNIQUE NOT NULL,
    param_name VARCHAR(128) NOT NULL,
    param_value JSONB DEFAULT '{}'::jsonb,
    rule_version VARCHAR(32) DEFAULT 'v1.0.0',
    category VARCHAR(32) DEFAULT 'system',
    description VARCHAR(255),
    updated_by VARCHAR(64),
    updated_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sys_attachment (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    file_name VARCHAR(255) NOT NULL,
    object_key VARCHAR(255) NOT NULL,
    file_url VARCHAR(255) NOT NULL,
    content_type VARCHAR(128) DEFAULT 'application/octet-stream',
    file_size INT DEFAULT 0,
    biz_type VARCHAR(64) DEFAULT 'general',
    biz_id VARCHAR(64),
    uploaded_by UUID,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS scheduled_job (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    job_code VARCHAR(64) UNIQUE NOT NULL,
    job_name VARCHAR(128) NOT NULL,
    cron_expr VARCHAR(64) NOT NULL,
    handler_name VARCHAR(128) NOT NULL,
    is_enabled BOOLEAN DEFAULT TRUE,
    last_run_at TIMESTAMP,
    last_status VARCHAR(32) DEFAULT 'idle',
    last_result JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP DEFAULT now()
);

CREATE TABLE IF NOT EXISTS leave_request (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES "user"(id),
    project_id UUID REFERENCES project(id),
    station_id UUID REFERENCES station(id),
    leave_type VARCHAR(32) DEFAULT '事假',
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    reason VARCHAR(255) DEFAULT '',
    status VARCHAR(32) DEFAULT '待审批',
    approver_id UUID REFERENCES "user"(id),
    approve_remark VARCHAR(255),
    reassigned BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT now(),
    updated_at TIMESTAMP DEFAULT now()
);
