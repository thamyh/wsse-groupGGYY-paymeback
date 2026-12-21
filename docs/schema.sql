-- 由 app/models.py 產生的 PostgreSQL 資料表結構（程式啟動時會自動建表，這份只是給人看的）
-- 重新產生：python -m app.dbtool --ddl docs/schema.sql

CREATE TABLE groups (
	id VARCHAR(36) NOT NULL, 
	name VARCHAR(50) NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	next_member_no INTEGER NOT NULL, 
	next_expense_no INTEGER NOT NULL, 
	next_payment_no INTEGER NOT NULL, 
	CONSTRAINT pk_groups PRIMARY KEY (id)
);

CREATE TABLE users (
	id SERIAL NOT NULL, 
	username VARCHAR(50) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_users PRIMARY KEY (id), 
	CONSTRAINT uq_users_username UNIQUE (username)
);

CREATE TABLE members (
	group_id VARCHAR(36) NOT NULL, 
	id VARCHAR(10) NOT NULL, 
	seq INTEGER NOT NULL, 
	name VARCHAR(50) NOT NULL, 
	CONSTRAINT pk_members PRIMARY KEY (group_id, id), 
	CONSTRAINT uq_members_group_id_name UNIQUE (group_id, name), 
	CONSTRAINT uq_members_group_id_seq UNIQUE (group_id, seq), 
	CONSTRAINT fk_members_group_id_groups FOREIGN KEY(group_id) REFERENCES groups (id) ON DELETE CASCADE
);

CREATE TABLE expenses (
	group_id VARCHAR(36) NOT NULL, 
	id VARCHAR(10) NOT NULL, 
	seq INTEGER NOT NULL, 
	description VARCHAR(100) NOT NULL, 
	payer_id VARCHAR(10) NOT NULL, 
	amount INTEGER NOT NULL, 
	split_type VARCHAR(10) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_expenses PRIMARY KEY (group_id, id), 
	CONSTRAINT fk_expenses_group_id_payer_id_members FOREIGN KEY(group_id, payer_id) REFERENCES members (group_id, id), 
	CONSTRAINT ck_expenses_amount_positive CHECK (amount > 0), 
	CONSTRAINT ck_expenses_split_type_valid CHECK (split_type IN ('equal', 'custom')), 
	CONSTRAINT uq_expenses_group_id_seq UNIQUE (group_id, seq), 
	CONSTRAINT fk_expenses_group_id_groups FOREIGN KEY(group_id) REFERENCES groups (id) ON DELETE CASCADE
);

CREATE TABLE payments (
	group_id VARCHAR(36) NOT NULL, 
	id VARCHAR(10) NOT NULL, 
	seq INTEGER NOT NULL, 
	from_member_id VARCHAR(10) NOT NULL, 
	to_member_id VARCHAR(10) NOT NULL, 
	amount INTEGER NOT NULL, 
	note VARCHAR(100), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_payments PRIMARY KEY (group_id, id), 
	CONSTRAINT fk_payments_group_id_from_member_id_members FOREIGN KEY(group_id, from_member_id) REFERENCES members (group_id, id), 
	CONSTRAINT fk_payments_group_id_to_member_id_members FOREIGN KEY(group_id, to_member_id) REFERENCES members (group_id, id), 
	CONSTRAINT ck_payments_amount_positive CHECK (amount > 0), 
	CONSTRAINT ck_payments_not_self CHECK (from_member_id <> to_member_id), 
	CONSTRAINT uq_payments_group_id_seq UNIQUE (group_id, seq), 
	CONSTRAINT fk_payments_group_id_groups FOREIGN KEY(group_id) REFERENCES groups (id) ON DELETE CASCADE
);

CREATE TABLE expense_shares (
	group_id VARCHAR(36) NOT NULL, 
	expense_id VARCHAR(10) NOT NULL, 
	member_id VARCHAR(10) NOT NULL, 
	amount INTEGER NOT NULL, 
	CONSTRAINT pk_expense_shares PRIMARY KEY (group_id, expense_id, member_id), 
	CONSTRAINT fk_expense_shares_group_id_expense_id_expenses FOREIGN KEY(group_id, expense_id) REFERENCES expenses (group_id, id) ON DELETE CASCADE, 
	CONSTRAINT fk_expense_shares_group_id_member_id_members FOREIGN KEY(group_id, member_id) REFERENCES members (group_id, id), 
	CONSTRAINT ck_expense_shares_amount_not_negative CHECK (amount >= 0)
);
