import os
import json
from pathlib import Path

ROBOTS_DIR = "robots-overview"

def merge_agent_rules(agent_list):
    merged = {}
    for agent in agent_list:
        name = agent.get("name", "").strip().lower()
        if not name:
            continue
        if name not in merged:
            merged[name] = {
                "name": agent["name"],
                "disallow": set(agent.get("disallow", [])),
                "allow": set(agent.get("allow", [])),
                "crawl_delay": agent.get("crawl_delay"),
            }
        else:
            merged[name]["disallow"].update(agent.get("disallow", []))
            merged[name]["allow"].update(agent.get("allow", []))
            if agent.get("crawl_delay"):
                merged[name]["crawl_delay"] = agent["crawl_delay"]
    return [
        {
            "name": v["name"],
            "disallow": sorted(v["disallow"]),
            "allow": sorted(v["allow"]),
            "crawl_delay": v["crawl_delay"],
        }
        for v in merged.values()
    ]

def normalize_robots_json(input_path):
    try:
        with open(input_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        for obj in data:
            if "agents" in obj and isinstance(obj["agents"], list):
                obj["agents"] = merge_agent_rules(obj["agents"])

        with open(input_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)

        print(f"Normalized {input_path}.")
    except Exception as e:
        print(f"Error processing {input_path}: {e}.")

def normalize_all(folder):
    for root, _, files in os.walk(folder):
        for file in files:
            if file == "robots.json":
                path = Path(root) / file
                normalize_robots_json(path)

if __name__ == "__main__":
    normalize_all(ROBOTS_DIR)
    folder = Path(ROBOTS_DIR)

    for path in folder.rglob("robots.json"):
        print(f"Reformatting {path}.")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)