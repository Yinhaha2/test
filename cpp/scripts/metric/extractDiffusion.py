def extract_diffusion(args):
    """
    extract subsystems metrics
    input: args
        current commit
        class_methods: ColumnFilter.java:includesAllColumns#SelectStatement.java:gatherQueriedColumns#SelectStatement.java:processPartition
    output:NS,ND,NF
        .//openjpa-kernel/src/main/java/org/apache/openjpa/meta/AbstractCFMetaDataFactory.java
        number of subsystem: openjpa-kernel is the subsystem
        number of directory: meta is the directory
        number of file:      AbstractCFMetaDataFactory.java is the file
    """
    class_methods = args[1]

    sub_systems = set()
    directorys = set()
    files = set()

    for class_method in class_methods:
        new_file_path = class_method['new_file_path']
        filename = class_method['change_file_name']
        sub_system = new_file_path.split('/')[0]  # 子系统
        directory = ''.join(new_file_path.split('/')[1:-1])  # 目录
        # print(directory)
        # print subSystem,directory,filename
        sub_systems.add(sub_system)
        directorys.add(directory)
        files.add(filename)
    number_sub_system = len(sub_systems)
    number_directory = len(directorys)
    number_file = len(files)
    return [number_sub_system, number_directory, number_file]  # 返回子系统长度，目录数，文件数

