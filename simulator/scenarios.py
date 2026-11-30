SCENARIOS = {
"A":{"name":"Normal employee activity","ground_truth":"benign_normal_activity","events":[
("successful_login","low","alice.james","192.0.2.20","Signed in from managed workstation","normal login"),
("normal_file_access","low","alice.james","192.0.2.20","Opened project planning document","normal file access")]},
"B":{"name":"Suspected account compromise","ground_truth":"suspicious_account_compromise","events":[
("failed_login","medium","sam.chen","198.51.100.77","Five failed login attempts","authentication anomaly"),
("unusual_login","high","sam.chen","198.51.100.77","Login at unusual time from unfamiliar network","authentication anomaly"),
("sensitive_file_access","high","sam.chen","198.51.100.77","Sensitive payroll folder accessed","sensitive access"),
("unusual_outbound_data_transfer","critical","sam.chen","198.51.100.77","Large synthetic transfer to external address","outbound transfer")]},
"C":{"name":"Legitimate admin or VPN activity","ground_truth":"legitimate_administration","events":[
("authorized_administrative_activity","medium","admin.robin","203.0.113.40","Approved VPN maintenance activity","administrative"),
("privilege_change","medium","admin.robin","203.0.113.40","Temporary maintenance role granted","administrative"),
("normal_file_access","low","admin.robin","203.0.113.40","Reviewed system configuration","administrative")]}
}
