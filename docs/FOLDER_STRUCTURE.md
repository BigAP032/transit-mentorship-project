# Folder structure

```
D:\Mentorship\
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   └── security.py
│   ├── db/
│   │   ├── __init__.py
│   │   ├── database.py
│   │   └── seed.py
│   ├── models/
│   │   ├── __init__.py
│   │   ├── message.py
│   │   ├── route.py
│   │   ├── route_stop.py
│   │   ├── segment.py
│   │   ├── stop.py
│   │   └── user.py
│   ├── routers/
│   │   ├── __init__.py
│   │   ├── buses.py
│   │   ├── routes.py
│   │   ├── segments.py
│   │   └── stops.py
│   ├── schemas/
│   │   ├── __init__.py
│   │   └── transit.py
│   └── services/
│       ├── __init__.py
│       ├── clock.py
│       ├── routing.py
│       └── simulation.py
├── docs/
│   ├── API.md
│   ├── PLAN.md
├── Plovdiv Transit/
├── tests/
│   ├── __init__.py
│   ├── test_api.py
│   ├── test_routing.py
│   ├── test_sample_data.py
│   └── test_simulation.py
├── .env.example
├── .gitignore
├── check_secrets.py
├── create_user.py
├── docker-compose.yml
├── load_env.py
├── README.md
├── requirements.txt
└── run_simulation.py
```
