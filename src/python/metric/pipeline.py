from src.python.metric.extractMetric import extract
from src.python.change.FindCodeChange import find_code_change
from src.python.metric.Constant import DATA_DIR, REPO_CODE_CHANGE_NAME, hadoop_repo
import os
from src.python.model.randomForest import predict_commit_change


# set_repo_name("austin")
# repo_name='austin'
if not os.path.exists(os.path.join(DATA_DIR, REPO_CODE_CHANGE_NAME)):
    find_code_change(repo_path=hadoop_repo, change_store_file=REPO_CODE_CHANGE_NAME)

# FIXME: missing parameter
extract()
predict_commit_change()
