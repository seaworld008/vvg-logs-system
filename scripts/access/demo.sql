-- Disposable demo database only. The inputs are deterministic apart from the clock.
INSERT INTO demo.store_gateway_access
(timestamp,createdtime,server_ip,domain,request_method,status,business_code,path,top_path,
responsetime,client_ip,version,source_topic,source_partition,source_offset)
SELECT now() - toIntervalSecond(t),now(),
       ['gateway','mini-gateway','activity-gateway','internal-gateway'][1+number%4],
       'demo.example.org','GET',if(seed%153=0,503,200),if(seed%31=0,409,200),
       ['/api/catalog/search','/api/cart/items','/api/pay/confirm','/api/login/token-check','/api/orders','/api/study/courses'][1+seed%6],
       '/api',if(seed%49=0,1.15+(seed%100)/100,0.015+(seed%300)/1000*(1+0.6*sin(t/34))),
       concat('192.0.2.',toString(seed%240+1)),'1.0.0','demo',0,number
FROM (SELECT number,cityHash64(number) AS seed,toInt32(number%900) AS t FROM numbers(36000))
WHERE seed%100 < 64+17*sin(t/48)+12*cos(t/23);
