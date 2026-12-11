export type DatabaseType = 'MariaDB' | 'PostgreSQL' | 'SQLite' | 'DuckDB' | 'ClickHouse'
export type DataSourceListItem = {
	title: string
	name: string
	owner: string
	owner_name: string
	status: 'Active' | 'Inactive'
	database_type: DatabaseType
	is_frappe_db: boolean
	is_site_db: boolean
	creation: string
	modified: string
	created_from_now: string
	modified_from_now: string
}

type BaseDataSource = {
	title: string
	database_type: DatabaseType
	status?: 'Active' | 'Inactive'
}

export type MariaDBDataSource = BaseDataSource & {
	database_type: 'MariaDB'
	host: string
	port: number
	database_name: string
	username: string
	password: string
	use_ssl: boolean
	ssl_ca?: string
}

export type PostgreSQLDataSource = BaseDataSource & {
	database_type: 'PostgreSQL'
	host: string
	port: number
	database_name: string
	schema: string
	username: string
	password: string
	use_ssl: boolean
	ssl_ca?: string
}

export type ClickHouseDataSource = BaseDataSource & {
	database_type: 'ClickHouse'
	host: string
	port: number
	database_name: string
	username: string
	password: string
	use_ssl: boolean
}

export type DuckDBDataSource = BaseDataSource & {
	database_type: 'DuckDB'
	database_name: string
}

export type DataSource =
	| MariaDBDataSource
	| PostgreSQLDataSource
	| DuckDBDataSource
	| ClickHouseDataSource
