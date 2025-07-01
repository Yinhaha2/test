void main(){
for(i=0;i<1000;i++){
    mysql_query("INSERT INTO table VALUES (...)"); // 每次循环都进行数据库操作
}
}
