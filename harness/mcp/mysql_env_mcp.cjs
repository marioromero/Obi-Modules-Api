#!/usr/bin/env node
/**
 * Lanzador del MCP MySQL/MariaDB para Obi Modules API.
 *
 * Lee las credenciales desde el .env de la aplicación (nunca desde el repo)
 * y arranca @benborla29/mcp-server-mysql en modo SOLO LECTURA.
 *
 * Uso:
 *   node harness/mcp/mysql_env_mcp.cjs obi
 *   node harness/mcp/mysql_env_mcp.cjs traro
 *
 * Perfiles (solo producción):
 *   obi    -> CASES_DB_*  (puede consultar todas las grupoint_obi_*)
 *   traro  -> TRARO_DB_*  (base del CRM, solo lectura)
 *
 * Lee Obi-Modules/.env (copia exacta de producción) y, si existe,
 * Obi-Modules/.env.harness (MCP_DB_HOST y credenciales FTP del harness).
 *
 * Si el host del perfil es local (localhost/127.0.0.1) se usa MCP_DB_HOST.
 * Esto es necesario porque el .env de producción corre en el servidor, pero
 * el MCP se ejecuta desde Windows y debe apuntar al host remoto.
 */

'use strict';

const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const LARAVEL_ROOT = path.join(REPO_ROOT, 'Obi-Modules');

function envCandidates() {
  // Orden de menor a mayor prioridad: .env de producción, overrides del
  // harness, archivo explícito y .env del directorio actual.
  const list = [
    path.join(LARAVEL_ROOT, '.env'),
    path.join(LARAVEL_ROOT, '.env.harness'),
    process.env.MCP_ENV_FILE,
    path.join(REPO_ROOT, '.env'),
    path.join(process.cwd(), '.env'),
  ];
  return [...new Set(list.filter(Boolean))];
}

function parseEnvFile(file) {
  const result = {};
  if (!fs.existsSync(file)) {
    return result;
  }

  for (const rawLine of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const line = rawLine.trim();
    if (line === '' || line.startsWith('#') || !line.includes('=')) {
      continue;
    }

    const splitAt = line.indexOf('=');
    const key = line.slice(0, splitAt).trim();
    let value = line.slice(splitAt + 1).trim();

    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }

    result[key] = value;
  }

  return result;
}

function loadEnv() {
  const env = {};
  const files = [];
  for (const file of envCandidates()) {
    if (!fs.existsSync(file)) {
      continue;
    }
    Object.assign(env, parseEnvFile(file));
    files.push(file);
  }
  return { files, env };
}

const PROFILES = {
  obi: {
    label: 'OBI producción',
    host: ['CASES_DB_HOST'],
    port: ['CASES_DB_PORT'],
    database: ['CASES_DB_DATABASE'],
    user: ['CASES_DB_USERNAME'],
    password: ['CASES_DB_PASSWORD'],
  },
  traro: {
    label: 'Traro CRM',
    host: ['TRARO_DB_HOST', 'DB_HOST'],
    port: ['TRARO_DB_PORT', 'DB_PORT'],
    database: ['TRARO_DB_DATABASE', 'DB_DATABASE'],
    user: ['TRARO_DB_USERNAME', 'DB_USERNAME'],
    password: ['TRARO_DB_PASSWORD', 'DB_PASSWORD'],
  },
};

function pick(env, keys) {
  for (const key of keys) {
    if (env[key] !== undefined && env[key] !== '') {
      return env[key];
    }
  }
  return '';
}

function isLoopback(host) {
  return ['localhost', '127.0.0.1', '::1', ''].includes(String(host || '').toLowerCase());
}

function die(message) {
  process.stderr.write(`[obi-mcp-mysql] ${message}\n`);
  process.exit(1);
}

const profileName = (process.argv[2] || process.env.MCP_DB_PROFILE || 'obi').toLowerCase();
const profile = PROFILES[profileName];

if (!profile) {
  die(`Perfil desconocido "${profileName}". Usa "obi" o "traro".`);
}

const { files: envFiles, env } = loadEnv();

if (envFiles.length === 0) {
  die('No se encontró .env. Copia el .env de producción a Obi-Modules/.env o define MCP_ENV_FILE.');
}

let host = pick(env, profile.host);
let port = pick(env, profile.port) || '3306';
const database = pick(env, profile.database);
const user = pick(env, profile.user);
const password = pick(env, profile.password);

if (!database || !user) {
  die(`Faltan credenciales para el perfil "${profileName}" en ${envFiles.join(', ')}.`);
}

if (isLoopback(host)) {
  host = process.env.MCP_DB_HOST || env.MCP_DB_HOST || env.CASES_DB_HOST || host;
}

if (isLoopback(host)) {
  die(
    `El host del perfil "${profileName}" es local y no hay MCP_DB_HOST. ` +
      'Define MCP_DB_HOST=tusitioexpress.cl (o el host remoto) en Obi-Modules/.env.'
  );
}

const mysqlEnv = {
  ...process.env,
  MYSQL_HOST: host,
  MYSQL_PORT: port,
  MYSQL_USER: user,
  MYSQL_PASS: password || '',
  MYSQL_DB: database,
  MYSQL_TIMEZONE: '-04:00',
  MYSQL_CONNECT_TIMEOUT: '10000',
  MYSQL_RATE_LIMIT: '120',
  // Solo lectura: el MCP nunca debe escribir en producción.
  ALLOW_INSERT_OPERATION: 'false',
  ALLOW_UPDATE_OPERATION: 'false',
  ALLOW_DELETE_OPERATION: 'false',
  ALLOW_DDL_OPERATION: 'false',
  MULTI_DB_WRITE_MODE: 'false',
};

// Log informativo por stderr (stdout está reservado para el protocolo MCP).
process.stderr.write(
  `[obi-mcp-mysql] perfil=${profileName} (${profile.label}) db=${database} host=${host} env=${envFiles.join(',')}\n`
);

const isWindows = process.platform === 'win32';
const command = isWindows ? 'npx.cmd' : 'npx';

const child = spawn(command, ['-y', '--quiet', '@benborla29/mcp-server-mysql'], {
  env: mysqlEnv,
  stdio: 'inherit',
  shell: isWindows,
});

child.on('error', (error) => {
  die(`No se pudo iniciar el servidor MCP: ${error.message}`);
});

child.on('exit', (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
    return;
  }

  process.exit(code === null ? 1 : code);
});

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    if (!child.killed) {
      child.kill(signal);
    }
  });
}
