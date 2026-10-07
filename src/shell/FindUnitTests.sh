#!/bin/bash

MposRepoDir=/Users/jinfu/Documents/workspace/Git/Mpos2
cd $MposRepoDir
branches=`git branch -a`
for branch in ${branches[@]}
do
    echo ${branch}
    echo ${branch} >> unittest.txt
    git checkout ${branch}
    unit_test=`find ./ -name "*Test*" -print`
    echo $unit_test >> unittest.txt
done
