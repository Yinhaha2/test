# 循环不变查询检测报告

项目路径: /root/new_perf/repo/archive/IMOC-Aiops-Monitor-Release
检测时间: 2025-04-14 17:47:50
检测到问题数量: 1

## 问题详情

### 问题 1: Loop-invariant query

- **类**: com.huawei.it.aiops.service.impl.MonitorDataServiceImpl
- **在方法中找到问题**: countCard4SubType
- **调用的方法**: isSysManager
- **数据库函数**: com.huawei.it.aiops.dao.UserRoleDao#queryUserRoles
- **文件路径**: /root/new_perf/repo/archive/IMOC-Aiops-Monitor-Release/ProjectCode/src/main/java/com/huawei/it/aiops/service/impl/MonitorDataServiceImpl.java
- **调用链**: com.huawei.it.aiops.service.impl.MonitorDataServiceImpl#countCard4SubType -> com.huawei.it.aiops.service.impl.MonitorDataServiceImpl#isSysManager -> com.huawei.it.aiops.dao.UserRoleDao#queryUserRoles

**问题代码**:
```java
for (ResourcePo subtypePo : subtypeList) {
            CardCountQueryParam queryParam = new CardCountQueryParam();
            queryParam.setTenant(ContextManager.getCurrentTenantAccount());
            queryParam.setCiTypeIdList(typeIdList);
            queryParam.setIsOpen(queryReq.getIsOpen());
            if (isSysManager()) {
                queryParam.setIsSys(YES);
            } else {
                queryParam.setIsSys(NO);
            }
            queryParam.setAccount(ContextManager.getCurrentUserAccount());
            List<Integer> ciSubTypeIdList = new ArrayList<>();
            ciSubTypeIdList.add(Integer.parseInt(subtypePo.getId()));
            queryParam.setCiSubTypeIdList(ciSubTypeIdList);
            int num = monitorDataDao.countCard(queryParam);
            subtypePo.setCount(num);
            subtypePoList.add(subtypePo);
        }
```

**优化建议**:
> 将查询移出循环，避免重复执行相同的查询操作。

