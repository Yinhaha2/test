import subprocess
import os
import sh

from utilConstant import *


def get_release_commit_hivecorev3():
    """
    find the corresponding release if that commit is a release commit
    :return: release commit
    """
    runtime_path = os.getcwd()
    sh.cd(mobeewave_hivecorev3)

    tag_commit_cmd = "git show-ref --tags"
    tag_commits = subprocess.getoutput(tag_commit_cmd)

    sh.cd(runtime_path)
    with open(data_path+"hivecorev3_release_commit.txt", "w") as f:
        f.write(tag_commits)
    print(tag_commits)


get_release_commit_hivecorev3()
