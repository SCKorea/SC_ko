beforeset=set()
afterset=set()
with open("3dglyphlist_old.txt",'r') as ff:
    before=ff.read()
    beforeset=set(before)
with open("3dglyphlist.txt",'r') as ff:
    after=ff.read()
    afterset=set(after)
#print(before)
#print(after)
with open("difflist.txt",'w') as ff:
    diffset=afterset-beforeset
    #diffset=afterset.difference(beforeset)
    diffset=list(diffset)
    diffset.sort()
    print(diffset)
    for ch in diffset:
        ff.write(ch)
        #print(ch,end='')
