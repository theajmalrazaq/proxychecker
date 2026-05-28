#!/usr/bin/env python3
import asyncio
import re
import sys
import time
from dataclasses import dataclass

import aiohttp
from aiohttp_socks import ProxyConnector
from rich.console import Console
from rich.table import Table
from rich.live import Live
from rich.progress import Progress, SpinnerColumn, BarColumn, TextColumn, MofNCompleteColumn
from rich.panel import Panel
from rich.text import Text

TEST_URL = "http://httpbin.org/ip"
TIMEOUT = 10
MAX_CONCURRENT = 50


@dataclass
class ProxyResult:
    proxy: str
    status: str = "pending"
    response_time: float = 0.0
    protocol: str = "unknown"
    location: str = "unknown"
    google: str = "—"
    error: str = ""


def parse_proxies(text: str) -> list[str]:
    proxies = []
    for line in text.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        line = re.sub(r'\s*\{\{.*?\}\}\s*', '', line).strip()
        if re.match(r'^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d+$', line):
            proxies.append(line)
    return proxies


async def check_proxy(proxy: str, protocol: str, timeout: int) -> tuple[bool, float]:
    proxy_url = f"{protocol}://{proxy}"
    start = time.monotonic()
    try:
        if protocol in ("socks5", "socks4"):
            connector = ProxyConnector.from_url(proxy_url)
            async with aiohttp.ClientSession(connector=connector) as session:
                async with session.get(
                    TEST_URL,
                    timeout=aiohttp.ClientTimeout(total=timeout),
                    ssl=False,
                ) as resp:
                    if resp.status == 200:
                        elapsed = (time.monotonic() - start) * 1000
                        return True, elapsed
        else:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    TEST_URL,
                    proxy=proxy_url,
                    timeout=aiohttp.ClientTimeout(total=timeout),
                    ssl=False,
                ) as resp:
                    if resp.status == 200:
                        elapsed = (time.monotonic() - start) * 1000
                        return True, elapsed
    except Exception:
        pass
    return False, 0.0


async def get_proxy_location(ip: str) -> str:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"http://ip-api.com/json/{ip}?fields=country,city",
                timeout=aiohttp.ClientTimeout(total=5),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    city = data.get("city", "")
                    country = data.get("country", "")
                    if city and country:
                        return f"{city}, {country}"
                    return country or "unknown"
    except Exception:
        pass
    return "unknown"


async def check_google_access(proxy: str, protocol: str, timeout: int) -> bool:
    proxy_url = f"{protocol}://{proxy}"
    try:
        if protocol in ("socks5", "socks4"):
            connector = ProxyConnector.from_url(proxy_url)
            async with aiohttp.ClientSession(connector=connector) as session:
                async with session.get(
                    "http://www.google.com",
                    timeout=aiohttp.ClientTimeout(total=timeout),
                    ssl=False,
                ) as resp:
                    return resp.status == 200
        else:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    "http://www.google.com",
                    proxy=proxy_url,
                    timeout=aiohttp.ClientTimeout(total=timeout),
                    ssl=False,
                ) as resp:
                    return resp.status == 200
    except Exception:
        return False


async def check_single_proxy(proxy: str, timeout: int) -> ProxyResult:
    result = ProxyResult(proxy=proxy)

    for proto in ("http", "socks5", "socks4"):
        alive, ms = await check_proxy(proxy, proto, timeout)
        if alive:
            result.status = "alive"
            result.response_time = ms
            result.protocol = proto
            ip = proxy.split(":")[0]
            result.location = await get_proxy_location(ip)
            google_ok = await check_google_access(proxy, proto, timeout)
            result.google = "YES" if google_ok else "NO"
            return result

    result.status = "dead"
    return result


async def run_checks(proxies: list[str], timeout: int, concurrency: int) -> list[ProxyResult]:
    console = Console()
    results: list[ProxyResult] = []
    semaphore = asyncio.Semaphore(concurrency)

    progress = Progress(
        SpinnerColumn(),
        TextColumn("[bold blue]Checking proxies..."),
        BarColumn(),
        MofNCompleteColumn(),
        TextColumn("[green]{task.fields[alive]}[/green] alive | [red]{task.fields[dead]}[/red] dead"),
        console=console,
    )

    alive_count = 0
    dead_count = 0

    async def bounded_check(proxy: str, task_id):
        nonlocal alive_count, dead_count
        async with semaphore:
            result = await check_single_proxy(proxy, timeout)
            results.append(result)
            if result.status == "alive":
                alive_count += 1
            else:
                dead_count += 1
            progress.update(task_id, advance=1, alive=alive_count, dead=dead_count)

    with progress:
        task_id = progress.add_task("checking", total=len(proxies), alive=0, dead=0)
        tasks = [bounded_check(p, task_id) for p in proxies]
        await asyncio.gather(*tasks)

    return results


def display_results(results: list[ProxyResult], console: Console):
    alive = [r for r in results if r.status == "alive"]
    dead = [r for r in results if r.status == "dead"]

    alive.sort(key=lambda r: r.response_time)

    table = Table(title="Proxy Check Results", show_lines=False)
    table.add_column("#", style="dim", width=5)
    table.add_column("Proxy", style="cyan", min_width=22)
    table.add_column("Status", justify="center", width=8)
    table.add_column("Location", style="magenta", min_width=20)
    table.add_column("Google", justify="center", width=8)
    table.add_column("Response Time", justify="right", width=14)
    table.add_column("Protocol", justify="center", width=10)

    for i, r in enumerate(alive, 1):
        speed_color = "green" if r.response_time < 1000 else "yellow" if r.response_time < 3000 else "red"
        google_display = "[bold green]YES[/bold green]" if r.google == "YES" else "[bold red]NO[/bold red]"
        table.add_row(
            str(i),
            r.proxy,
            "[bold green]ALIVE[/bold green]",
            r.location,
            google_display,
            f"[{speed_color}]{r.response_time:.0f} ms[/{speed_color}]",
            r.protocol.upper(),
        )

    for i, r in enumerate(dead, len(alive) + 1):
        table.add_row(
            str(i),
            r.proxy,
            "[bold red]DEAD[/bold red]",
            "-",
            "-",
            "-",
            "-",
        )

    console.print()
    console.print(table)

    console.print()
    summary = Table.grid(padding=(0, 2))
    summary.add_column()
    summary.add_column()
    summary.add_row("[bold]Total:[/bold]", str(len(results)))
    summary.add_row("[bold green]Alive:[/bold green]", str(len(alive)))
    summary.add_row("[bold red]Dead:[/bold red]", str(len(dead)))
    if alive:
        avg_ms = sum(r.response_time for r in alive) / len(alive)
        fastest = alive[0]
        summary.add_row("[bold]Avg Response:[/bold]", f"{avg_ms:.0f} ms")
        summary.add_row("[bold]Fastest:[/bold]", f"{fastest.proxy} ({fastest.response_time:.0f} ms)")
    console.print(Panel(summary, title="Summary", border_style="blue"))


def export_alive(results: list[ProxyResult], filename: str):
    alive = [r for r in results if r.status == "alive"]
    alive.sort(key=lambda r: r.response_time)
    with open(filename, "w") as f:
        for r in alive:
            f.write(f"{r.proxy}\n")
    return len(alive)


def main():
    console = Console()

    console.print(Panel(
        Text("Proxy Checker", style="bold white", justify="center"),
        subtitle="Paste proxies below, then press Ctrl+D (or Ctrl+Z on Windows) to start",
        border_style="blue",
    ))

    if not sys.stdin.isatty():
        raw_input = sys.stdin.read()
    else:
        console.print("[dim]Paste your proxy list, then press Ctrl+D to begin checking:[/dim]\n")
        lines = []
        try:
            while True:
                lines.append(input())
        except EOFError:
            pass
        raw_input = "\n".join(lines)

    proxies = parse_proxies(raw_input)

    if not proxies:
        console.print("[red]No valid proxies found in input.[/red]")
        sys.exit(1)

    console.print(f"\n[bold]Found {len(proxies)} proxies. Starting check...[/bold]\n")

    results = asyncio.run(run_checks(proxies, TIMEOUT, MAX_CONCURRENT))
    display_results(results, console)

    alive = [r for r in results if r.status == "alive"]
    if alive:
        filename = "alive_proxies.txt"
        count = export_alive(results, filename)
        console.print(f"\n[green]Exported {count} alive proxies to {filename}[/green]")


if __name__ == "__main__":
    main()
