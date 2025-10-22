import os
import csv
import json
from urllib.parse import urlparse

ROBOTS_DIR = "robots-overview"
CURLIE_DIR = "robots-curlie"

def clean_domain_name(domain):
    domain = domain.lower()
    if domain.startswith("www."):
        domain = domain[4:]

    return domain

def domain_from_url(url):
    parsed = urlparse(url.strip())
    domain = parsed.netloc

    return clean_domain_name(domain)

def get_csv_data(csv_path):
    domains = set()
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        for row in reader:
            if row:
                domains.add(domain_from_url(row[0]))

    return domains

def update_robots(json_path, domain_to_category):
    changed = False
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    for entry in data:
        raw_domain = entry.get("domain", "")
        normalized = clean_domain_name(raw_domain)

        if normalized in domain_to_category:
            new_category = domain_to_category[normalized]
            if entry.get("category") != [new_category]:
                entry["category"] = [new_category]
                changed = True

    if changed:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    return changed

def main():
    domain_to_category = {}

    for filename in os.listdir(CURLIE_DIR):
        if filename.startswith("robotstxt-") and filename.endswith(".csv"):
            category = filename.replace("robotstxt-", "").replace(".csv", "")
            csv_path = os.path.join(CURLIE_DIR, filename)
            domains = get_csv_data(csv_path)
            for d in domains:
                domain_to_category[d] = category 

    for crawl_folder in os.listdir(ROBOTS_DIR):
        crawl_path = os.path.join(ROBOTS_DIR, crawl_folder)
        if not os.path.isdir(crawl_path):
            continue

        for robots_folder in os.listdir(crawl_path):
            robots_path = os.path.join(crawl_path, robots_folder)
            if not os.path.isdir(robots_path):
                continue

            json_path = os.path.join(robots_path, "robots.json")
            if os.path.isfile(json_path):
                updated = update_robots(json_path, domain_to_category)
                if updated:
                    print(f"Updated categories in {json_path}.")

if __name__ == "__main__":
    main()