VENDOR_CONFIGS = {
    "tricentis": {
        "name": "Tricentis",
        "data_source": "tricentis",
        "color": "#00B388",
        "products": ["Tosca", "qTest", "NeoLoad", "Testim", "LiveCompare", "Vera"],
        "keywords": [
            "software testing", "test automation", "QA", "quality assurance",
            "performance testing", "continuous testing", "SAP testing",
            "Salesforce testing", "ServiceNow testing", "test management"
        ],
        # Spend categories are derived from the dataset's `type` column at load
        # time (see spend_processor._derive_categories) — not hand-maintained.
        "spend_categories": [],
        "competitor_categories": [],
        "complementary_categories": [],
        "opportunity_signals": [
            "digital transformation", "ERP upgrade", "Salesforce implementation",
            "ServiceNow rollout", "software modernization", "cloud migration",
            "application testing", "DevOps", "CI/CD"
        ]
    },
    "datadog": {
        "name": "DataDog",
        "data_source": "datadog",
        "color": "#632CA6",
        "products": ["Infrastructure Monitoring", "APM", "Log Management", "SIEM", "Cloud Cost"],
        "keywords": [
            "observability", "monitoring", "APM", "log management",
            "cloud monitoring", "application performance", "SIEM", "DevOps monitoring"
        ],
        # Derived from the dataset's `type` column at load time.
        "spend_categories": [],
        "competitor_categories": [],
        "complementary_categories": [],
        "opportunity_signals": [
            "cloud migration", "observability", "infrastructure modernization",
            "DevOps", "multi-cloud", "microservices", "Kubernetes",
            "log aggregation", "real-time monitoring"
        ]
    },
    "horizon3": {
        "name": "Horizon3",
        "data_source": "horizon3",
        "color": "#E8501A",
        "products": ["NodeZero", "Autonomous Pentesting", "Attack Path Analysis"],
        "keywords": [
            "penetration testing", "pentest", "attack simulation", "red team",
            "vulnerability assessment", "autonomous security testing",
            "attack path", "cybersecurity assessment", "ransomware readiness"
        ],
        # Derived from the dataset's `type` column at load time.
        "spend_categories": [],
        "competitor_categories": [],
        "complementary_categories": [],
        "opportunity_signals": [
            "penetration testing", "red team", "attack simulation", "ransomware",
            "zero trust validation", "compliance testing", "vulnerability management",
            "security posture", "CISA requirements", "NIST compliance"
        ]
    },
    "fortinet": {
        "name": "Fortinet",
        "color": "#EE3124",
        "products": ["NGFW", "FortiGate", "SD-WAN", "FortiAnalyzer", "FortiManager", "FortiEDR", "FortiSASE", "FortiSwitch"],
        "keywords": [
            "network security", "firewall", "zero-trust", "zero trust", "NGFW",
            "SD-WAN", "network infrastructure", "perimeter security",
            "intrusion prevention", "IPS", "ZTNA", "network monitoring",
            "threat detection", "cybersecurity", "secure access"
        ],
        # Derived from the dataset's `type` column at load time.
        "spend_categories": [],
        "competitor_categories": [],
        "complementary_categories": [],
        "opportunity_signals": [
            "network modernization", "zero trust", "SD-WAN", "firewall refresh",
            "network upgrade", "cybersecurity", "network segmentation",
            "secure remote access", "WAN optimization"
        ]
    },
    "commvault": {
        "name": "Commvault",
        "color": "#0066CC",
        "products": ["Backup", "Recovery", "Metallic", "Disaster Recovery", "Cloud Backup", "Data Protection", "HyperScale X"],
        "keywords": [
            "backup", "recovery", "disaster recovery", "data protection",
            "ransomware", "resilience", "business continuity", "BCP",
            "data management", "archival", "storage", "DR plan"
        ],
        "data_source": "commvault",
        # Derived from the dataset's `type` column at load time.
        "spend_categories": [],
        "competitor_categories": [],
        "complementary_categories": [],
        "opportunity_signals": [
            "disaster recovery", "data backup", "business continuity",
            "ransomware protection", "data resilience", "cloud migration",
            "data archival", "RTO", "RPO"
        ]
    }
}
