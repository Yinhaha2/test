# 官方 Ubuntu 22.04。本地缓存镜像 ubuntu.tar 不入库。
FROM ubuntu:22.04

# 项目目录
ARG PROJECT_ROOT=/root/new_perf/perf/perfjit
ARG TARGET_PATH=/root/new_perf/repo/target

# 设置环境变量防止 tzdata 等卡住
ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONPATH=$PROJECT_ROOT
ENV no_proxy=127.0.0.1,localhost,huawei.com,172.17.0.0/16
ENV NO_PROXY=127.0.0.1,localhost,huawei.com,172.17.0.0/16
# 新增 Java 环境变量
ENV JAVA_HOME=/usr/lib/jvm/java-11-openjdk-amd64
ENV PATH=$JAVA_HOME/bin:$PATH

# 配置ubuntu源
# RUN sed -i 's|http://archive.ubuntu.com/ubuntu/|https://mirrors.aliyun.com/ubuntu/|g' /etc/apt/sources.list && \
#     sed -i 's|http://security.ubuntu.com/ubuntu/|https://mirrors.aliyun.com/ubuntu-security/|g' /etc/apt/sources.list

# 安装基础依赖和 cloc，并安装 OpenJDK 11
RUN apt-get update && apt-get install -y \
    python3 \
    python3-pip \
    git \
    curl \
    unzip \
    software-properties-common \
    cloc \
    openjdk-11-jdk \
    && rm -rf /var/lib/apt/lists/*

# 拷贝项目到容器中
COPY ./data/ $PROJECT_ROOT/data
COPY ./final_model_and_processors/ $PROJECT_ROOT/final_model_and_processors
COPY ./llm_detect/ $PROJECT_ROOT/llm_detect
COPY ./src/ $PROJECT_ROOT/src
COPY ./static_check/ $PROJECT_ROOT/static_check
COPY ./tools/ $PROJECT_ROOT/tools

# 安装 srcML，本地已有 .deb 文件
COPY ./srcml_1.0.0-1_ubuntu20.04.deb $PROJECT_ROOT
RUN dpkg -i $PROJECT_ROOT/srcml_1.0.0-1_ubuntu20.04.deb || apt-get install -f -y

# 配置 pip 镜像源
# RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple

# 安装额外的 Python 库，通过 pip 安装
COPY ./requirements.txt $PROJECT_ROOT
RUN pip install -r $PROJECT_ROOT/requirements.txt

# 设置工作目录
WORKDIR $PROJECT_ROOT

# 创建待检测代码仓 target 目录
RUN mkdir -p $TARGET_PATH

# 设置默认命令行为打印项目说明
CMD ["echo", "请将仓库放入 $TARGET_PATH，然后运行:python3 src/python/model/predict_data.py [--commit_id <commit_id>] [--repo_path <repo_path>]"]

