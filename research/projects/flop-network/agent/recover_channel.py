"""Run one existing-channel recovery under the original runtime lock."""
import fcntl,os,subprocess,signal,sys
from pathlib import Path
d=Path.home()/".local/share/flop-agent"
with (d/"runtime.lock").open("a+") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    env={k:os.environ[k] for k in ("PATH","HOME","TMPDIR") if k in os.environ}
    cmd=["npm","exec","--yes","--package=@flop-labs/cli@0.10.5","--","/bin/bash","-c",'exec node "$1" "$(command -v flop)" "${@:2}"',"recovery",str(Path(__file__).with_name("recover_channel.cjs")),*sys.argv[1:]]
    p=subprocess.Popen(cmd,env=env,start_new_session=True)
    try:
        rc=p.wait(timeout=190)
    except (subprocess.TimeoutExpired,KeyboardInterrupt):
        os.killpg(p.pid,signal.SIGTERM)
        try:p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid,signal.SIGKILL)
            p.wait()
        raise SystemExit("RECOVERY_UNCERTAIN_NO_RETRY")
    raise SystemExit(rc)
