# Proxy Checker

A fast async proxy checker that tests availability, speed, location, and Google access.

## Features

- Async checking with configurable concurrency (default: 50)
- Auto-detects protocol (HTTP, SOCKS4, SOCKS5)
- Shows proxy geolocation (city, country)
- Tests Google accessibility through each proxy
- Exports alive proxies sorted by speed
- Rich terminal UI with progress bar

## Usage

```bash
pip install -r requirements.txt
python checker.py
```

Paste your proxy list (format: `IP:PORT`), then press `Ctrl+D` to start.

You can also pipe a file:

```bash
python checker.py < proxies.txt
```

## Output

| Column | Description |
|--------|-------------|
| Proxy | IP:Port |
| Status | ALIVE / DEAD |
| Location | City, Country |
| Google | Whether google.com is reachable |
| Response Time | Latency in ms |
| Protocol | HTTP / SOCKS4 / SOCKS5 |

Alive proxies are exported to `alive_proxies.txt`.

## Requirements

- Python 3.10+
- `aiohttp`
- `aiohttp-socks`
- `rich`

Install with:

```bash
pip install -r requirements.txt
```
