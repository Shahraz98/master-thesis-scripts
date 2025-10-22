import os
import gzip
import json
import re
import argparse
import requests
import warcio
from bs4 import BeautifulSoup
from concurrent.futures import ProcessPoolExecutor
from requests.adapters import HTTPAdapter, Retry
from tqdm import tqdm
from homepage2vec.model import WebsiteClassifier

DATA_DIR = "robots"

# Common Crawl
BASE_URL = "https://data.commoncrawl.org/"
FEED_URL = "https://index.commoncrawl.org/collinfo.json"

def setup_session():
    session = requests.Session()
    retries = Retry(total=5, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504), raise_on_status=False)
    adapter = HTTPAdapter(max_retries=retries, pool_maxsize=32)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    return session

def handle_group(agents, agents_group, rules):
    if not agents_group:
        return

    existing_allows = list(rules["allow"])
    if not existing_allows and not rules["disallow"] and rules["empty_disallow"]:
        existing_allows = ["/"]

    for name in agents_group:
        agents.append(
            {
                "name": name,
                "disallow": list(rules["disallow"]),
                "allow": existing_allows[:],
                "crawl_delay": rules["crawl_delay"],
            }
        )

    agents_group.clear()
    rules["disallow"].clear()
    rules["allow"].clear()
    rules["crawl_delay"] = None
    rules["empty_disallow"] = False

def robots_parser(content):
    content = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    agents = []
    agents_group = []
    rules = {"disallow": [], "allow": [], "crawl_delay": None, "empty_disallow": False}

    for raw_line in content.split("\n"):
        line = raw_line.split("#", 1)[0].strip()
        if not line or "<" in line and re.search(r"<[^>]+>", line):
            continue
        if ":" not in line:
            continue

        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()

        if key == "user-agent":
            if agents_group and (rules["disallow"] or rules["allow"] or rules["crawl_delay"] is not None or rules["empty_disallow"]):
                handle_group(agents, agents_group, rules)
            agents_group.append(value.lower())
            continue

        if value == "":
            if key == "disallow":
                rules["empty_disallow"] = True
            continue

        if key == "disallow":
            rules["disallow"].append(value.lower())
        elif key == "allow":
            rules["allow"].append(value.lower())
        elif key == "crawl-delay":
            rules["crawl_delay"] = value

    if agents_group:
        handle_group(agents, agents_group, rules)

    return agents or None

def fetch_robots(session, url, output_path):
    try:
        with session.get(url, stream=True, timeout=20) as r:
            r.raise_for_status()
            with open(output_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
        return True
    except requests.RequestException as e:
        print(f"Error fetching {url}: {e}.")
        return False

def clean_html(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    return " ".join(soup.get_text(separator=" ").split())

def warc_iterator(warc_url, session):
    try:
        classifier = WebsiteClassifier()
        
        with session.get(warc_url, stream=True, timeout=20) as r:
            r.raise_for_status()
            
            gz = gzip.GzipFile(fileobj=r.raw)
            archive = warcio.ArchiveIterator(gz)

            domains = []
            for record in archive:
                if record.rec_type != "response":
                    continue

                uri = record.rec_headers.get_header("WARC-Target-URI")
                if not uri or not uri.startswith("http"):
                    continue

                body = record.content_stream().read().decode("utf-8", errors="ignore").strip()
                if not body or re.search(r"<[^>]+>", body):
                    continue

                agents = robots_parser(body)
                if not agents:
                    continue

                domain_name = uri.split("/")[2]
                category = ["Unavailable"]

                try:
                    website = classifier.fetch_website(domain_name)
                    if website and getattr(website, "html", None):
                        website.html = clean_html(website.html)
                        scores, _ = classifier.predict(website)
                        if scores:
                            category = [max(scores, key=scores.get)]
                except Exception as e:
                    print(f"Error classifying {domain_name}: {e}.")

                domains.append({"domain": domain_name, "agents": agents, "category": category})

            return domains

    except requests.RequestException as e:
        print(f"Error fetching {warc_url}: {e}.")
    except Exception as e:
        print(f"Error iterating {warc_url}: {e}.")

    return []

def session_wrapper(warc_url):
    session = setup_session()
    return warc_iterator(warc_url, session)

def get_crawl_ids(n, session):
    try:
        r = session.get(FEED_URL, timeout=20)
        r.raise_for_status()
        crawls = r.json()
        crawls.sort(key=lambda x: x["id"], reverse=True)
        return [c["id"] for c in crawls[:n]]
    except requests.RequestException as e:
        print(f"Error fetching {FEED_URL}: {e}.")
        return []

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--num_crawls", type=int, default=1)
    parser.add_argument("--test_limit", type=int, default=0)
    parser.add_argument("--max_domains", type=int, default=100) # per file
    parser.add_argument("--max_workers", type=int, default=4)
    args = parser.parse_args()

    session = setup_session()
    crawls = get_crawl_ids(args.num_crawls, session)
    if not crawls:
        print("No crawls found.")
        return

    for crawl in crawls:
        crawl_folder = os.path.join(DATA_DIR, crawl)
        os.makedirs(crawl_folder, exist_ok=True)

        paths_gz = os.path.join(crawl_folder, "robotstxt.paths.gz")
        paths_url = f"{BASE_URL}crawl-data/{crawl}/robotstxt.paths.gz"

        if not fetch_robots(session, paths_url, paths_gz):
            print(f"Error downloading {crawl}, skipping.")
            continue

        with gzip.open(paths_gz, "rt") as f:
            paths = [line.strip() for line in f if line.strip()]

        if args.test_limit > 0:
            paths = paths[:args.test_limit]

        folder_n = 1
        folder = os.path.join(crawl_folder, f"robots-{folder_n}")
        os.makedirs(folder, exist_ok=True)
        json_file = os.path.join(folder, "robots.json")

        all_data = []
        warc_urls = [BASE_URL + p for p in paths]

        with ProcessPoolExecutor(max_workers=args.max_workers) as executor:
            for result in tqdm(executor.map(session_wrapper, warc_urls), total=len(warc_urls)):
                if result:
                    all_data.extend(result)

                while len(all_data) >= args.max_domains:
                    chunk, all_data = all_data[:args.max_domains], all_data[:0] or all_data[args.max_domains:]

                    with open(json_file, "w", encoding="utf-8") as out:
                        json.dump(chunk, out, indent=2, ensure_ascii=False)

                    folder_n += 1
                    folder = os.path.join(crawl_folder, f"robots-{folder_n}")
                    os.makedirs(folder, exist_ok=True)
                    json_file = os.path.join(folder, "robots.json")

        if all_data:
            with open(json_file, "w", encoding="utf-8") as out:
                json.dump(all_data, out, indent=2, ensure_ascii=False)
        else:
            print(f"No data for {crawl}.")

if __name__ == "__main__":
    main()