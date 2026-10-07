import collections

method_change_file = '../../../data/Mpos_method_changed.txt'
with open(method_change_file) as f:
    lines = f.readlines()
    lines.reverse()
    dist_class_commit = collections.OrderedDict()
    commits = []  # record the commit order
    for line in lines:
        commit = line.split(',')[0]
        class_file = line.split(',')[2]
        if dist_class_commit.get(class_file) is None:
            dist_class_commit[class_file] = commit
        if commit not in commits:
            commits.append(commit)

# switch the class file and commit in the old dist
swap_dist = collections.OrderedDict()
for class_file,commit in dist_class_commit.iteritems():
    if swap_dist.get(commit) is None:
        swap_dist[commit] = [class_file]
    else:
        swap_dist[commit].append(class_file)

for k,v in swap_dist.iteritems():
    print (k, '\n', '\n'.join(v))
    # if(k == "bfc0fe7335b7261c9978350a26e6846852bdd646"):
    #     break

