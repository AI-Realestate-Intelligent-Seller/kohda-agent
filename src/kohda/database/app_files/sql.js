// SQL Server needs no ; between statements, so there every word that starts another one is refused.
const TSQL_OTHER = /\b(merge|exec|execute|drop|alter|create|truncate|grant|revoke|deny|commit|rollback|begin|save|declare|waitfor|if|while|goto|return|use|kill|dbcc|backup|restore|shutdown|reconfigure|bulk|print|raiserror|throw|output|openrowset|opendatasource|openquery|openxml|readtext|writetext|updatetext|enable|disable|send|receive|xp_\w+|sp_\w+|sql_logins|syslogins)\b/i;

function tsql(sql, bad) {
  const bare = sql.replace(/'(?:[^']|'')*'|\[(?:[^\]]|\]\])*\]|"(?:[^"]|"")*"/g, " x ");
  if (/--|\/\*|['"[]/.test(bare)) throw bad("No comments, and every quote and bracket closed, please.");
  const other = TSQL_OTHER.exec(bare);
  if (other) throw bad(`${other[0]} can't be used here (a column with that name goes in [brackets]).`);
  const count = (re) => (bare.match(re) || []).length;
  const write = /^\s*(insert|update|delete)\b/i.test(bare);
  if (count(/\b(insert|update|delete)\b/gi) > (write ? 1 : 0) || count(/\bset\b/gi) > (/^\s*update\b/i.test(bare) ? 1 : 0))
    throw bad("Send one statement.");
  if (count(/\binto\b/gi) > (/^\s*insert\b/i.test(bare) ? 1 : 0)) throw bad("INTO can't be used here.");
}

function checked(sql, words, engine) {
  const mysql = engine === "mysql";
  const bad = (why) => new Refused(400, "refused", why);
  if (typeof sql !== "string" || !sql.trim()) throw bad("The SQL is empty.");
  if (sql.includes(";")) throw bad("Send one statement, with no ; anywhere in it.");
  const word = (/^\s*([A-Za-z]+)/.exec(sql) || [])[1];
  if (!word || !words.includes(word.toLowerCase())) throw bad(`Start with ${words.join(", ").toUpperCase()}.`);
  const bare = sql.replace(/["`]/g, "");
  const outside = OUTSIDE.exec(bare);
  if (outside) throw bad(`${outside[0]} can't be used here.`);
  if (mysql && /\bmysql\s*\./i.test(bare)) throw bad("The server's own tables can't be used here.");
  if (mysql && /^\s*show\b/i.test(sql) && !/^\s*show\s+(full\s+)?(create\s+table|tables|columns|index|table\s+status)\b/i.test(sql))
    throw bad("Only SHOW TABLES, COLUMNS, INDEX and CREATE TABLE work here.");
  if (engine === "mssql") tsql(sql, bad);
  return sql.trim();
}

function table(result, max, sql) {
  const rows = (result && result.rows) || [];
  const columns = (result && result.columns) || (rows[0] && !Array.isArray(rows[0]) ? Object.keys(rows[0]) : []);
  // a statement that names a secret column could show it under another name: then no text is shown
  const named = (sql.replace(/'[^']*'/g, "").match(/\w+/g) || []).some(isSecret);
  const list = rows.slice(0, max).map((r) => (Array.isArray(r) ? r : columns.map((c) => r[c])));
  return { columns, rows: list.map((r) => r.map((v, i) => plain(v, named || isSecret(columns[i])))), hidden: named };
}

const TABLES = {
  postgresql: `select n.nspname::text as s, c.relname::text as t, c.reltuples::float8 as n, a.attname::text as c,
  format_type(a.atttypid, a.atttypmod) as k, not a.attnotnull as nullable, pg_get_expr(d.adbin, d.adrelid) as def,
  exists (select 1 from pg_constraint p where p.conrelid = c.oid and p.contype = 'p' and a.attnum = any(p.conkey)) as pk,
  (select f.confrelid::regclass::text || '.' || fa.attname::text from pg_constraint f join pg_attribute fa on fa.attrelid = f.confrelid
    and fa.attnum = f.confkey[1] where f.conrelid = c.oid and f.contype = 'f' and f.conkey[1] = a.attnum and cardinality(f.conkey) = 1 limit 1) as ref,
  (select json_agg(e.enumlabel order by e.enumsortorder)::text from pg_enum e where e.enumtypid = a.atttypid) as vals
from pg_class c join pg_namespace n on n.oid = c.relnamespace join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
left join pg_attrdef d on d.adrelid = c.oid and d.adnum = a.attnum
where c.relkind in ('r', 'p', 'v', 'm', 'f') and not c.relispartition and n.nspname <> 'information_schema' and left(n.nspname, 3) <> 'pg_'
  and has_schema_privilege(n.oid, 'usage') and has_table_privilege(c.oid, 'select')
order by (n.nspname <> 'public'), n.nspname, c.relname, a.attnum limit ${MAX_COLUMNS}`,
  mysql: `select '' as s, c.table_name as t, coalesce(b.table_rows, -1) as n, c.column_name as c, c.column_type as k,
  c.is_nullable = 'YES' as nullable, c.column_default as def, c.column_key = 'PRI' as pk,
  (select concat(u.referenced_table_name, '.', u.referenced_column_name) from information_schema.key_column_usage u
    where u.table_schema = c.table_schema and u.table_name = c.table_name and u.column_name = c.column_name
    and u.referenced_table_name is not null limit 1) as ref, null as vals
from information_schema.columns c join information_schema.tables b on b.table_schema = c.table_schema and b.table_name = c.table_name
where c.table_schema = database() order by c.table_name, c.ordinal_position limit ${MAX_COLUMNS}`,
  sqlite: `select '' as s, m.name as t, -1 as n, p.name as c, p.type as k, p."notnull" = 0 as nullable, p.dflt_value as def, p.pk > 0 as pk,
  (select f."table" || '.' || coalesce(f."to", 'id') from pragma_foreign_key_list(m.name) f where f."from" = p.name limit 1) as ref, null as vals
from sqlite_master m join pragma_table_info(m.name) p
where m.type in ('table', 'view') and m.name not like 'sqlite_%' order by m.name, p.cid limit ${MAX_COLUMNS}`,
  mssql: `select top (${MAX_COLUMNS}) case when s.name = 'dbo' then '' else s.name end as s, o.name as t,
  coalesce((select sum(p.rows) from sys.partitions p where p.object_id = o.object_id and p.index_id in (0, 1)), -1) as n, c.name as c,
  y.name as k, c.is_nullable as nullable, object_definition(c.default_object_id) as def,
  case when exists (select 1 from sys.index_columns ic join sys.indexes i on i.object_id = ic.object_id and i.index_id = ic.index_id
    where i.is_primary_key = 1 and ic.object_id = c.object_id and ic.column_id = c.column_id) then 1 else 0 end as pk,
  (select top (1) object_name(f.referenced_object_id) + '.' + col_name(f.referenced_object_id, f.referenced_column_id)
    from sys.foreign_key_columns f where f.parent_object_id = c.object_id and f.parent_column_id = c.column_id) as ref, null as vals
from sys.objects o join sys.schemas s on s.schema_id = o.schema_id join sys.columns c on c.object_id = o.object_id
join sys.types y on y.user_type_id = c.user_type_id where o.type in ('U', 'V') and o.is_ms_shipped = 0
order by s.name, o.name, c.column_id`,
};
const NAME = {
  postgresql: "select current_database()::text as name",
  mysql: "select database() as name",
  sqlite: "select 'SQLite' as name",
  mssql: "select db_name() as name",
};

/** Fails unless everything here really shares one transaction, so nothing Kohda only tries can stay. */
async function oneTransaction(run, engine) {
  const no = new Refused(500, "no_transaction", "The route doesn't run in one transaction.");
  if (engine === "mssql") {
    const r = (await run("select @@trancount as n", "rows")).rows[0];
    if (!(Number(Array.isArray(r) ? r[0] : r.n) > 0)) throw no;
  } else if (engine === "sqlite") {
    try {
      await run("begin", "count");
    } catch (e) {
      if (/within a transaction/i.test(String((e && e.message) || "") + String((e && e.cause && e.cause.message) || ""))) return; // already in one
      throw no;
    }
    await run("rollback", "count");
    throw no;
  } else {
    try {
      await run("savepoint kohda_check", "count");
      await run("release savepoint kohda_check", "count");
    } catch (e) {
      if (!/prepared statement protocol/i.test(String(e && e.message))) throw no;
    }
  }
}

// SQL Server: its own batch, so the limits end with it and never reach the app's other queries.
const batch = (limits, sql) => `exec sp_executesql N'${`set nocount on; ${limits} set lock_timeout 5000; ${sql}`.replace(/'/g, "''")}'`;

async function work(run, p, engine) {
  const pg = engine === "postgresql";
  const READ = pg ? ["select", "with", "table", "values", "explain", "show"]
    : engine === "mysql" ? ["select", "with", "show", "explain"]
    : engine === "sqlite" ? ["select", "with", "values", "explain"] : ["select", "with"];
  if (pg) {
    if (p.op === "tables" || p.op === "query") await run("set transaction read only", "count");
    await run("set local statement_timeout = '15s'", "count");
    await run("set local lock_timeout = '5s'", "count");
  }
  await oneTransaction(run, engine);
  if (p.op === "tables") {
    const name = await run(NAME[engine], "rows");
    const got = await run(TABLES[engine], "rows");
    const columns = ["s", "t", "n", "c", "k", "nullable", "def", "pk", "ref", "vals"];
    const cells = (r, names) => (Array.isArray(r) ? r : names.map((c) => r[c])).map((v) => plain(v, false));
    return { database: cells(name.rows[0], ["name"])[0], columns: got.rows.map((r) => cells(r, columns)) };
  }
  if (p.op === "query") {
    const sql = checked(p.sql, READ, engine);
    const whole = /^\s*(show|explain)\b/i.test(sql);
    const hint = engine === "mysql" ? "/*+ MAX_EXECUTION_TIME(15000) */ " : "";
    const got = await run(whole ? sql : engine === "mssql" ? batch(`set rowcount ${MAX_ROWS + 1};`, sql)
      : `select ${hint}* from (\n${sql}\n) as kohda_q limit ${MAX_ROWS + 1}`, "rows");
    const shown = table(got, MAX_ROWS, sql);
    return { ...shown, count: shown.rows.length, more: got.rows.length > MAX_ROWS };
  }
  if (p.op !== "preview" && p.op !== "change") throw new Refused(400, "refused", "Unknown request.");
  const sql = checked(p.sql, ["insert", "update", "delete"], engine);
  if (p.op === "change" && !(Number.isInteger(p.rows) && p.rows > 0)) throw new Refused(400, "refused", "No row count.");
  if (engine === "mysql") {
    const got = await run(`select table_name as t from information_schema.tables where table_schema = database()
      and table_type = 'BASE TABLE' and engine not in ('InnoDB', 'ndbcluster')`, "rows");
    const names = got.rows.map((r) => String(Array.isArray(r) ? r[0] : r.t).toLowerCase());
    const fixed = names.find((n) => sql.toLowerCase().includes(n));
    if (fixed) throw new Refused(400, "refused", `${fixed} can't undo changes (its engine has no transactions), so Kohda doesn't change it.`);
  }
  const first = (r) => Number(Array.isArray(r.rows[0]) ? r.rows[0][0] : r.rows[0].n);
  const returning = (pg || engine === "sqlite") && /\breturning\b/i.test(sql);
  let got, count;
  if (engine === "mssql") {
    got = { rows: [] };
    count = first(await run(batch("", `${sql}; select @@rowcount as n`), "rows"));
  } else {
    got = await run(sql, returning ? "rows" : "count");
    if (pg) await run("set constraints all immediate", "count");
    count = engine === "sqlite" ? first(await run("select changes() as n", "rows"))
      : Number((got && got.count) ?? (returning ? got.rows.length : NaN));
  }
  if (!Number.isInteger(count)) throw new Refused(500, "no_count", "The database didn't say how many rows it touched.");
  if (p.op === "change") return { count, changed: count === p.rows };
  return { ...(returning ? table(got, SAMPLE, sql) : { columns: [], rows: [] }), count };
}

/**
 * body: the request's JSON body. engine: "postgresql", "mysql" (MariaDB too), "sqlite" (libSQL and Turso too) or "mssql".
 * transaction(work): opens one transaction with the app's own database connection and awaits work(run) inside it. It must
 * commit when work returns and roll back when work throws. run(sql, want) sends the text as it is, with no parameters,
 * and gives { rows, columns?, count? }: rows when want is "rows", the number of rows touched as count when it is "count".
 * Answers { status, body }: send body as JSON with that status.
 */
export async function kohdaData(body, { engine, transaction }) {
  return answered(body, engine, async (p, note) => {
    if (!TABLES[engine]) throw new Refused(500, "engine", "The route names a database Kohda doesn't know.");
    let answer = null;
    let undoing = false;
    try {
      await transaction(async (run) => {
        answer = await work(run, p, engine);
        if (p.op === "change" && answer.changed) {
          note.at = "saving";
          return;
        }
        undoing = true;
        throw new Error("kohda: undo");
      });
    } catch (e) {
      if (!undoing) throw e;
      return answer;
    }
    if (undoing) throw new Refused(500, "not_undone", "The route didn't roll its transaction back.");
    return answer;
  });
}
