#!/bin/bash
#set -xi #for debug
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
TEST_LOG=report/test.log
FAIL_TEST=report/failedtest.log
CHECKOUT_LOG=report/git-checkout.log
OUT_RUNTIME=report/runtime.csv
OUT_PERF=report/perfcounter.csv
#store the test file into array lines
lines=($(cat ${MVN_TEST}))
cd $DIR
for line in ${lines[@]}
do
    # get commit and test
	IFS=', ' read -r -a array <<< "$line"
    BEFORE_COMMIT=${array[0]}
    AFTER_COMMIT=${array[1]}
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
        echo ${COMMIT}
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
        executionTime=`dotnet test --filter "FullyQualifiedName=${TESTCLASS}.${TESTMETHOD}" 2>&1| grep "Total time:"`

        echo ${executionTime}
        if [ "$executionTime" = "" ]
        then
          echo "The process runtime is too short."
          echo ${line},"\tThe process runtime is too short." >> ../$FAIL_TEST
          continue
        fi
        echo ${line} >> ../$OUT_RUNTIME
        echo ${line} >> ../$OUT_PERF
        echo ${executionTime} >> ../$OUT_PERF
        pkill -9 dotnet
        for i in $( seq 1 10 )
        do
          echo $i,test
          (python ../Scripts/perfsys.py ${TESTPATH} "${executionTime}" &)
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
