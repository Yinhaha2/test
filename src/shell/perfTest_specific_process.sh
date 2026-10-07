#!/bin/bash
set -xi #for debug
##########################Mvn test in commit level##############################
#dotnet  --filter "FullyQualifiedName=${TESTCLASS}.${TESTMETHOD}"
#rundir: mobeewave
#input : hivecore3_changemethod_impacted_test.txt
#output: runtime.csv, perfcounter.csv
################################################################################
DIR=../HiveCoreV3
Mvntest()
{
#define file names
MVN_TEST=hivecore3_changemethod_impacted_test.txt
TEST_LOG=test.log
FAIL_TEST=failedtest.log
CHECKOUT_LOG=git-checkout.log
OUT_RUNTIME=runtime.csv
OUT_PERF=perfcounter.csv
#store the test file into array lines
lines=($(cat ${MVN_TEST}))
cd $DIR
for line in ${lines[@]}
do
    # get commit and test
	IFS=', ' read -r -a array <<< "$line"
    BEFORE_COMMIT=${array[0]}
    AFTER_COMMTE=${array[1]}
    TESTCLASS_TESTMETHOD=${array[2]}
    TESTCLASS=${TESTCLASS_TESTMETHOD%:*}  # get test class
    TESTCLASS=${TESTCLASS#*/}  # remove the left /
    TESTPATH=${TESTCLASS%%/*}
    TESTCLASS=${TESTCLASS%.*}
    TESTCLASS=${TESTCLASS//\//\.}  # replace / to .
    TESTMETHOD=${TESTCLASS_TESTMETHOD#*:}  # get test name
    echo ${line}
    #(mvn clean > /dev/null 2>&1)

    for COMMIT in ${BEFORE_COMMIT} ${AFTER_COMMIT}
    do
        (git checkout -f ${COMMIT} 1>>../${CHECKOUT_LOG} 2>&1)
        echo ${line} >> ../${TEST_LOG}
        build_result=`dotnet test --filter "FullyQualifiedName=${TESTCLASS}.${TESTMETHOD}" 2>&1 | grep "Test Run Successful"`
#        build_result=`echo "${build_log}" | grep "Test Run Successful"`
        echo "${build_result}" >> ../${TEST_LOG}
        # if the test is failed, then skip it.
        if [ "$build_result" != "Test Run Successful." ]
        then
          echo ${build_result}
          echo ${line} >> ../$FAIL_TEST
          continue
        fi
#        executionTime=`dotnet test --filter "FullyQualifiedName=${TESTCLASS}.${TESTMETHOD}" 2>&1| grep "Total time:"`
        dotnet test --filter "FullyQualifiedName=${TESTCLASS}.${TESTMETHOD}" > /dev/null 2>&1 &

        flag=1  # 1 means process is not started
        while [ "$flag" -eq 1 ]
        do
            sleep 1  # sleep 1 second
            process_id=`ps -eo pid,cmd,args | grep "vstest.console.dll" | grep -v grep | head -1 | awk '{print $1}'`
            if [ -n "$process_id" ]; then
                echo "process is started"
                flag=2   # 2 means process started
            fi
        done

        while [ "$flag" -eq 2 ]
        do
            sleep .5  # sleep 0.5 second
            process_runtime=`ps -eo etimes,pid | grep ${process_id} | grep -v grep | awk '{print $1}'`
            if [ -z "$process_runtime" ]; then
                echo "process is finished"
                flag=0  # 0 means process finish
            else
                process_previous_runtime=${process_runtime}  # store the process runtime
            fi
        done
        wait
        process_runtime=${process_previous_runtime}

        echo ${process_runtime}
        if [ "$process_runtime" = "" ]
        then
          echo "The process runtime is too short."
          echo ${line},"\tThe process runtime is too short." >> ../$FAIL_TEST
          continue
        fi
        echo ${line} >> ../$OUT_RUNTIME
        echo ${line} >> ../$OUT_PERF
        echo ${process_runtime} >> ../$OUT_PERF
        pkill -9 dotnet
        for i in $( seq 1 10 )
        do
          (python ../Scripts/perfsys.py ${TESTPATH} "${process_runtime}" &)
          TestTime=`dotnet test --filter "FullyQualifiedName=${TESTCLASS}.${TESTMETHOD}" 2>&1| grep "Total time:"`
#          TestTime=`(echo "${build_log}" | grep "Total time:")`
          echo $TestTime >> ../$OUT_RUNTIME

          pid=`ps -ef | grep '[p]ython ../Scripts/perfsys.py' | awk '{ print $2 }'`
          if [ "$pid" != "" ]
          then
            kill -9 $pid
          fi
          pkill -9 dotnet
        done
    done
done
}
#call function Mvntest
Mvntest
