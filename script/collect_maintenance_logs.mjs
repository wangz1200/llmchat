import { mkdir, open } from 'node:fs/promises';
import { homedir } from 'node:os';
import { dirname, join, posix, resolve } from 'node:path';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { isIPv4 } from 'node:net';
import { parseArgs } from 'node:util';

const defaultTarget = '10.133.95.149';
const defaultContainers = ['kingbase', 'redis', 'milvus-standalone', 'milvus-etcd', 'milvus-minio'];
const defaultLogDir = fileURLToPath(new URL('../.tmp/maintenance-logs/', import.meta.url));
const defaultSkillDir = join(homedir(), '.codex', 'skills', 'gx-bastion-ssh');
const maxLogBytes = 64 * 1024;

const help = `用法: node script/collect_maintenance_logs.mjs [选项]

通过 GX 堡垒机收集 llmchat 巡检结果和运行日志。正常运行时交互式输入两次密码。

  --check                      检查本机堡垒机运行环境
  --target IP                  目标服务器，默认 ${defaultTarget}
  --user NAME                  目标 SSH 账号，默认 user
  --bastion IP                 堡垒机，默认 10.133.94.6
  --bastion-user NAME          堡垒机账号，默认 wangzhen
  --approver NAME              堡垒机要求指定的单级审批人
  --expected-hostname NAME     额外校验目标主机名
  --project-dir ABS_PATH       服务器项目目录，默认 /home/user/repo/llmchat
  --container NAME             要读取日志的容器，可重复，替换默认的项目依赖容器
  --app-log ABS_PATH            额外读取的服务器日志文件，可重复
  --journal-unit NAME          读取指定 systemd 单元的日志，可重复
  --hours N                    Docker 和 journal 回溯小时数，默认 24，范围 1–168
  --tail N                     单个日志来源最多读取的行数，默认 200，范围 1–2000
  --log-dir PATH               本机输出目录，默认仓库下 .tmp/maintenance-logs
  --skill-dir PATH             本机 gx-bastion-ssh 技能目录
  --help                       显示帮助

每个日志来源还限制为最后 64 KiB。普通文件按末尾行数读取。
退出码 0 表示已执行的检查通过，1 表示运行失败或有检查异常。`;

function readOptions() {
  const { values } = parseArgs({
    options: {
      check: { type: 'boolean' },
      help: { type: 'boolean', short: 'h' },
      target: { type: 'string', default: defaultTarget },
      user: { type: 'string', default: 'user' },
      bastion: { type: 'string', default: '10.133.94.6' },
      'bastion-user': { type: 'string', default: 'wangzhen' },
      approver: { type: 'string' },
      'expected-hostname': { type: 'string' },
      'project-dir': { type: 'string', default: '/home/user/repo/llmchat' },
      container: { type: 'string', multiple: true },
      'app-log': { type: 'string', multiple: true },
      'journal-unit': { type: 'string', multiple: true },
      hours: { type: 'string', default: '24' },
      tail: { type: 'string', default: '200' },
      'log-dir': { type: 'string', default: defaultLogDir },
      'skill-dir': { type: 'string', default: defaultSkillDir },
    },
  });
  if (!isIPv4(values.target) || !isIPv4(values.bastion)) {
    throw new Error('--target 和 --bastion 需要填写 IPv4 地址');
  }
  for (const value of [values['project-dir'], ...(values['app-log'] ?? [])]) {
    if (!posix.isAbsolute(value) || /[\x00-\x1f]/.test(value)) {
      throw new Error('--project-dir 和 --app-log 需要填写服务器上的绝对路径');
    }
  }
  for (const [name, maximum] of [['hours', 168], ['tail', 2000]]) {
    if (!/^[1-9]\d*$/.test(values[name]) || Number(values[name]) > maximum) {
      throw new Error(`--${name} 需要填写 1 到 ${maximum} 的整数`);
    }
  }
  for (const name of [...(values.container ?? []), ...(values['journal-unit'] ?? [])]) {
    if (!/^[a-zA-Z0-9][a-zA-Z0-9_.@-]*$/.test(name)) {
      throw new Error('容器和 systemd 单元需要填写准确的名称');
    }
  }
  return values;
}

function readPassword(prompt) {
  const { stdin, stderr } = process;
  if (!stdin.isTTY) throw new Error('请在 PowerShell 或 Windows Terminal 中交互运行');
  stderr.write(prompt);
  const originalMode = stdin.isRaw;
  stdin.setEncoding('utf8');
  stdin.setRawMode(true);

  return new Promise((resolvePassword, reject) => {
    let password = '';
    function finish(error) {
      stdin.off('data', onInput);
      stdin.pause();
      stdin.setRawMode(Boolean(originalMode));
      stderr.write('\n');
      if (error) reject(error);
      else resolvePassword(password);
    }
    function onInput(chunk) {
      for (const char of chunk) {
        if (char === '\x03') return finish(new Error('已取消'));
        if (char === '\r' || char === '\n') {
          return finish(password ? undefined : new Error('密码不能为空'));
        }
        if (char === '\u007f' || char === '\b') password = [...password].slice(0, -1).join('');
        else if (char >= ' ') password += char;
      }
    }
    stdin.on('data', onInput);
    stdin.resume();
  });
}

function quote(value) {
  return `'${value.replaceAll("'", "'\\''")}'`;
}

function timestamp(date) {
  const part = number => String(number).padStart(2, '0');
  return `${date.getFullYear()}-${part(date.getMonth() + 1)}-${part(date.getDate())}`
    + `_${part(date.getHours())}${part(date.getMinutes())}${part(date.getSeconds())}`;
}

function probeCommands() {
  const http = [
    ['问答会话', 18000, '/chat/session/id', 401],
    ['文件', 18000, '/file/list', 401],
    ['同步任务', 18000, '/task/list', 401],
    ['Milvus', 9091, '/healthz', 200],
    ['Embedding', 21000, '/health', 200],
    ['Rerank', 22000, '/health', 200],
  ];
  const tcp = [['MCP', 18101], ['Kingbase', 8019], ['Redis', 6379], ['Milvus gRPC', 19530]];
  return [
    'status=0',
    'http() { code=$(curl --noproxy "*" -sS -o /dev/null -w "%{http_code}" --max-time 3 "$2") && [ "$code" = "$3" ] || status=1; printf "%s HTTP %s (expected %s)\n" "$1" "$code" "$3"; }',
    'tcp() { if timeout 2s bash -c "</dev/tcp/127.0.0.1/$2" 2>/dev/null; then result=open; else result=unavailable; status=1; fi; printf "%s TCP %s %s\n" "$1" "$2" "$result"; }',
    ...http.map(([name, port, path, expected]) => `http ${quote(name)} 'http://127.0.0.1:${port}${path}' ${expected}`),
    ...tcp.map(([name, port]) => `tcp ${quote(name)} ${port}`),
    'exit "$status"',
  ].join('\n');
}

// Encode raw logs so their terminal control sequences cannot interfere with the SSH session.
function boundedLog(command) {
  return `bash -o pipefail -c ${quote(`( ${command} ) 2>&1 | tail -c ${maxLogBytes} | base64 -w 0`)}`;
}

async function collect(session, options, capture, write) {
  const projectDir = quote(options['project-dir']);
  const workerPid = 'pid=$(cat public/lock/worker.pid) || exit 1\n'
    + 'case "$pid" in ""|0|*[!0-9]*) printf "Invalid worker PID\\n"; exit 1;; esac\n';
  await capture('主机资源', 'status=0\ndate -Is || status=1\nuptime || status=1\nfree -h || status=1\ndf -h / || status=1\nexit "$status"');
  await capture('llmchat 后台 Worker', `cd ${projectDir} || exit 1\n${workerPid}`
    + 'ps -o pid,ppid,stat,etime,comm -p "$pid" || exit 1\n'
    + '[ "$(readlink -f "/proc/$pid/cwd")" = "$(pwd -P)" ] || { echo "Worker cwd differs from project"; exit 1; }\n'
    + 'case "$(ps -o stat= -p "$pid")" in ""|Z*|X*) exit 1;; esac');
  await capture('服务连通性', probeCommands());

  const localDocker = 'docker --host unix:///var/run/docker.sock';
  const serverVersion = `timeout 8s ${localDocker} version --format '{{.Server.Version}}'`;
  const access = await capture('Docker 访问方式与服务端版本',
    `unset DOCKER_HOST DOCKER_CONTEXT\nif ${serverVersion} 2>/dev/null; then echo 'docker_access=direct';\n`
    + `elif command -v sudo >/dev/null && timeout 8s sudo -n ${localDocker} version --format '{{.Server.Version}}'; then echo 'docker_access=sudo';\n`
    + "else echo 'Docker socket unavailable'; exit 1; fi");
  if (access.exitCode === 0) {
    const docker = `${access.stdout.includes('docker_access=sudo') ? 'sudo -n ' : ''}${localDocker}`;
    await capture('Docker 镜像', `unset DOCKER_HOST DOCKER_CONTEXT; timeout 12s ${docker} image ls`);
    await capture('Docker 容器状态', `unset DOCKER_HOST DOCKER_CONTEXT; timeout 12s ${docker} ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'`);
    for (const container of new Set(options.container ?? defaultContainers)) {
      await capture(`Docker 日志 ${container}`, boundedLog('unset DOCKER_HOST DOCKER_CONTEXT; '
        + `timeout 15s ${docker} logs --timestamps --since '${options.hours}h' --tail ${options.tail} -- ${quote(container)}`), true);
    }
  }

  const discovery = await session.exec(`cd ${projectDir} || exit 0\n`
    + 'for file in nohup.out llmchat.log logs/llmchat.log logs/app.log logs/worker.log; do\n'
    + '  if [ -f "$file" ] && [ -r "$file" ]; then printf "file\\t%s\\n" "$(readlink -f -- "$file")"; fi\n'
    + 'done\n'
    + 'pid=$(cat public/lock/worker.pid 2>/dev/null) || exit 0\n'
    + 'case "$pid" in ""|0|*[!0-9]*) exit 0;; esac\n'
    + '[ "$(readlink -f "/proc/$pid/cwd")" = "$(pwd -P)" ] || exit 0\n'
    + 'parent=$(ps -o ppid= -p "$pid" | tr -d " ")\n'
    + 'for proc in "$pid" "$parent"; do\n'
    + '  [ "$(readlink -f "/proc/$proc/cwd")" = "$(pwd -P)" ] || continue\n'
    + '  for fd in 1 2; do\n'
    + '    file=$(readlink "/proc/$proc/fd/$fd" 2>/dev/null) || file=unknown\n'
    + '    case "$file" in /dev/pts/*|/dev/tty*) type=terminal;; pipe:*) type=pipe;; socket:*) type=socket;; /dev/null) type=discarded;; *) type=unknown;; esac\n'
    + '    if [ -f "$file" ] && [ -r "$file" ]; then type=file; printf "file\\t%s\\n" "$file"; fi\n'
    + '    printf "stream\\tPID %s fd %s %s\\n" "$proc" "$fd" "$type"\n'
    + '  done\n'
    + 'done\nexit 0');
  session.drain();
  const records = discovery.stdout.split('\n');
  const streams = records.filter(record => record.startsWith('stream\t')).map(record => record.slice(7));
  const discovered = records.filter(record => record.startsWith('file\t')).map(record => record.slice(5))
    .filter(file => posix.isAbsolute(file) && !/[\x00-\x1f]/.test(file));
  const files = new Set([...(options['app-log'] ?? []), ...discovered]);
  const units = new Set(options['journal-unit']);
  await write('\n=== llmchat 应用日志来源 ===\n');
  if (streams.length) await write(`${streams.join('\n')}\n`);
  if (!files.size && !units.size) {
    await write('未找到可读的应用日志文件。应用若只输出到终端，历史输出无法通过本次 SSH 读取。可使用 --app-log 或 --journal-unit 指定持久化来源。\n');
    console.log('未找到可读的 llmchat 应用日志文件，详情见维护日志。');
  }
  for (const file of files) {
    await capture(`llmchat 应用日志 ${file}`, boundedLog(`file=${quote(file)}; `
      + '[ -f "$file" ] && [ -r "$file" ] || { echo "Log file missing or unreadable"; exit 1; }; '
      + `timeout 10s tail -c ${maxLogBytes} -- "$file" | tail -n ${options.tail}`), true);
  }
  for (const unit of units) {
    await capture(`systemd 日志 ${unit}`, boundedLog('timeout 12s journalctl --no-pager --output=short-iso '
      + `--unit ${quote(unit)} --since '${options.hours} hours ago' --lines ${options.tail}`), true);
  }
}

async function main() {
  const options = readOptions();
  if (options.help) {
    console.log(help);
    return;
  }
  const skillUrl = pathToFileURL(resolve(options['skill-dir'], 'scripts', 'gx_bastion_ssh.mjs'));
  const { preflight, connect } = await import(skillUrl);
  const runtime = await preflight();
  if (!runtime.ready) throw new Error(`堡垒机运行环境缺失，请运行 ${join(options['skill-dir'], 'scripts', 'setup.ps1')}`);
  if (options.check) {
    console.log('GX 堡垒机本机运行环境已就绪');
    return;
  }

  const startedAt = new Date();
  const output = resolve(options['log-dir'], `llmchat-${options.target}-${timestamp(startedAt)}-${process.pid}.log`);
  await mkdir(dirname(output), { recursive: true, mode: 0o700 });
  const log = await open(output, 'wx', 0o600);
  const passwords = {};
  const redact = text => Object.values(passwords).filter(Boolean)
    .reduce((value, password) => value.replaceAll(password, '[REDACTED]'), text);
  const write = text => log.writeFile(redact(text.replace(/[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]/g, '')));
  let session;
  let failures = 0;
  let phase = '读取凭据';
  try {
    await write(`llmchat 日常维护日志\n开始时间 ${startedAt.toISOString()}\n目标 ${options.target}\n`
      + `Docker 与 journal 回溯 ${options.hours} 小时，每个日志来源最多 ${options.tail} 行、${maxLogBytes} 字节\n`
      + 'HTTP 检查只记录状态码，TCP 检查只确认端口可连接。\n');
    passwords.bastionPassword = await readPassword('堡垒机密码（隐藏输入）: ');
    passwords.targetPassword = await readPassword('服务器 SSH 密码（隐藏输入）: ');
    phase = '堡垒机登录及 SSH 核验';
    console.log('正在登录堡垒机并核验目标服务器…');
    session = await connect({
      bastionHost: options.bastion,
      bastionUser: options['bastion-user'],
      targetHost: options.target,
      targetUser: options.user,
      expectedHostname: options['expected-hostname'] ?? (options.target === defaultTarget ? 'admin1-NF5468M6' : undefined),
      approver: options.approver,
      purpose: 'llmchat 日常巡检和运行日志采集',
      ...passwords,
    });
    const { user, hostname, address } = session.identity;
    await write(`SSH 核验 ${user}@${hostname} (${address})\n`);
    console.log(`已连接 ${hostname}，正在采集日志…`);
    phase = '采集日志';
    await collect(session, options, async (title, command, encoded = false) => {
      await write(`\n=== ${title} ===\n`);
      const result = await session.exec(command, { timeoutMs: 35_000 });
      session.drain();
      const payload = result.stdout.trim();
      if (encoded && !/^[\da-z+/]*={0,2}$/i.test(payload)) {
        await write(`${result.stdout.trimEnd()}\n日志传输格式异常\n`);
        failures += 1;
        return result;
      }
      const stdout = encoded ? Buffer.from(payload, 'base64').toString('utf8') : result.stdout;
      await write(`${stdout.trimEnd() || '（无输出）'}\n退出码 ${result.exitCode}\n`);
      if (result.exitCode !== 0) failures += 1;
      return result;
    }, write);
    await write(`\n结束时间 ${new Date().toISOString()}\n非零退出检查 ${failures} 项\n`);
    if (failures) {
      process.exitCode = 1;
      console.error(`有 ${failures} 项检查异常，请查看日志。`);
    }
  } catch (error) {
    process.exitCode = 1;
    const message = redact(`${phase}失败：${error.message}`);
    await write(`\n${message}\n`);
    console.error(message);
  } finally {
    session?.close();
    await log.close();
    console.log(`维护日志 ${output}`);
  }
}

main().catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
