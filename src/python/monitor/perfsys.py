import psutil
import subprocess
import time
import sys

psutillog = "../report/perfcounter.csv"


def get_pid(process_name, test_path):
    cmd = "ps aux | grep '%s' | grep -v grep" % process_name
    info = subprocess.getoutput(cmd)

    processes = info.split('\n')
    for process in processes:
        if test_path in process:
            process_id = process.split()[1]
            return process_id  # return process id
    return -1


def perf(process_id, runtime):
    print(process_id)
    try:
        p = psutil.Process(process_id)
        wait_time = runtime - 4
        if wait_time < 0:
            wait_time = runtime - (runtime / 4)
        time.sleep(wait_time)
        # the process exists
        with open(psutillog, 'a') as f:
            f.write(str(p.cpu_times()) + '\n' + str(p.memory_full_info()) +
                    '\n' + str(p.io_counters()) + '\n')#记录CPU使用率，内存使用率，IO计数器
    except Exception as e:

        with open(psutillog, 'a') as f:
            f.write("Error: {}\n".format(str(e)))


if __name__ == "__main__":
    # process_name = "vstest.console.dll"
    process_name = "dotnet test"
    test_path = sys.argv[1]
    runtime = sys.argv[2]
    # print(runtime, process_name)
    print(runtime)
    if ":" in runtime:
        # minute = runtime.split(':')[0]
        runtime = runtime.split('Total time: ')[1].split(' ')[0]
    try:
        runtime = float(runtime)
    except Exception as e:
        print("Error in Python: {}\n".format(str(e)))
        with open(psutillog, 'a') as f:
            f.write("Error: {}\n".format(str(e)))
        sys.exit(1)
    for second in range(1, 10):
        pid = get_pid(process_name, test_path)
        if pid != -1:
            perf(int(pid), runtime)
            break
        time.sleep(1)


