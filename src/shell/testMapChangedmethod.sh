#!/bin/bash

MposRepoDir=/Users/jinfu/Documents/workspace/Git/Mpos2
cd $MposRepoDir

test_result=map_changedmethod_test.txt
changedMethodFile=methodchange_covered.txt
changedCoverList=($(cat ${changedMethodFile}))

for line in ${changedCoverList[@]}
do
    IFS=', ' read -r -a array <<< "$line"
    commit=${array[0]}
    echo $commit
    change_cover_class_method=${array[1]}
    change_cover_method=${change_cover_class_method#*:}
    echo $change_cover_method
    git checkout -f $commit 1> /dev/null 2> /dev/null
    tests=`grep -r "${change_cover_method}(" * | grep "Test"`
    echo $commit,$tests,${change_cover_class_method} >> ../${test_result}
done
