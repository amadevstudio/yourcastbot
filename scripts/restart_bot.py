import datetime
import subprocess
from config import work_dir


def restart():
    records_dir = work_dir
    bash_command = "supervisorctl restart yourcast"
    print("!!!!!RESTARTED!!!!!\n\n\n", datetime.datetime.now(), flush=True)
    process = subprocess.Popen(
        bash_command.split(), stdout=subprocess.PIPE, cwd=records_dir)
    output, error = process.communicate()
    print(output, error, flush=True)


def print_top_memory():
    """One snapshot of top by memory, its first 20 lines. `top -b` without `-n 1` ran until the pipe
    broke and was never waited for: a zombie every time."""
    done = subprocess.run(["top", "-b", "-n", "1", "-o", "+%MEM"], capture_output=True, text=True, timeout=30)
    print('TOP MEMORY USAGE', flush=True)
    print("\n".join(done.stdout.splitlines()[:20]), "\nError:", done.stderr, flush=True)
