#!/bin/bash
#set -x #for debug
########################## build to find the successful commit##################
################################################################################
DIR=Test
Mvntest()
{
#define headcommit names
HeadCommit=b8cb36da9b57f59bfa6cdc1106bc73ffb9c35035

FAILED_TEST=failedcommit.txt
DECCESSTEST=seccesscommit.txt

#get parent commit
Parent_COMMIT=`git rev-parse ${HeadCommit}^`
#store the test file into array lines
lines=($(cat ${MVN_TEST}))
cd $DIR
for line in ${lines[@]}
do
    COMMIT=${line%#*}
    TEST=${line#*#}
    echo ${line}
    #(mvn clean > /dev/null 2>&1)
    (git checkout ${COMMIT} 1>>../git-checkout.log 2>&1)
    (mvn install -DskipTests -DskipShade >> ../mvn-install.log 2>&1)
    echo ${line} >> ../test.log
    build_log=`mvn surefire:test -fn -Dtest=$TEST -DfailIfNoTests=false 2>&1`
    build_result=`echo "${build_log}" | grep BUILD`
    echo "${build_result}" >> ../test.log
    # if the test is failed, the skip it.
    if [ "$build_result" != "[INFO] BUILD SUCCESS" ]
    then
      echo ${build_result}
      echo ${line} >> ../$FAIL_TEST
      continue
    fi
    build_log=`mvn surefire:test -fn -Dtest=$TEST -DfailIfNoTests=false 2>&1`
    executionTime=`(echo "${build_log}" | grep "Time elapsed:")`
    echo $executionTime
    if [ "$executionTime" = "" ]
    then
      echo "Error no time elapsed found."
      echo ${line} >> ../$FAIL_TEST
      continue
    fi
     echo ${line} >> ../$OUT_RUNTIME
     echo ${line} >> ../$OUT_PERF
     echo $executionTime >> ../$OUT_PERF
     pkill -9 java
    for i in $( seq 1 30 )
    do
      (python ../perfsys.py "surefire" "${executionTime}" &)
      build_log=`mvn surefire:test -fn -Dtest=$TEST -DfailIfNoTests=false 2>&1`
      TestTime=`(echo "${build_log}" | grep "Time elapsed:")`
      echo $TestTime >> ../$OUT_RUNTIME
      TestTime=`(echo "${build_log}" | grep "Total time")`
      echo $TestTime >> ../$OUT_RUNTIME
      pid=`ps -ef | grep '[p]ython ../perfsys.py' | awk '{ print $2 }'`
      if [ "$pid" != "" ]
      then
        kill -9 $pid
      fi
      pkill -9 java
    done
done
}
#call function Mvntest
Mvntest
