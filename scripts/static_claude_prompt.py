import pandas as pd
import csv
import json
import re
import time
import random
import os
from anthropic import Anthropic

# ----------------------------
# CONFIGURATION
# ----------------------------

# Legge la API key dal file
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(SCRIPT_DIR, "anthropic_api_key.txt")
with open(KEY_FILE, "r", encoding="utf-8") as f:
    API_KEY = f.read().strip()

MODEL_NAME = "claude-sonnet-4-20250514"
TEMPERATURE = 0
MAX_TOKENS = 2000

INPUT_FILE = os.path.join(SCRIPT_DIR, "dirty.csv")
OUTPUT_FILE = os.path.join(SCRIPT_DIR, "llm_property_check_results.csv")

USE_API = True  # False = simulazione senza chiamate API

client = Anthropic(api_key=API_KEY)

# ----------------------------
# FIX CSV FORMAT
# ----------------------------

FIXED_FILE = INPUT_FILE + ".fixed.csv"

with open(INPUT_FILE, "r", encoding="utf-8") as f:
    raw_text = f.read()

lines = raw_text.splitlines()
header = lines[0]
body_text = "\n".join(lines[1:])

pattern = re.compile(
    r'^([A-Za-z0-9][A-Za-z0-9_\-]*_v[0-9]+),([^,]*),"((?:[^"]|"")*)","((?:[^"]|"")*)",(TRUE|FALSE)\s*$',
    re.MULTILINE
)

with open(FIXED_FILE, "w", encoding="utf-8", newline="") as f:
    writer = csv.writer(f, quoting=csv.QUOTE_ALL)
    writer.writerow(["contract_id","property_id","solidity_code","property_description","ground_truth"])
    for match in pattern.finditer(body_text):
        contract_id, property_id, code, prop_desc, ground_truth = match.groups()
        code_fixed = code.replace("\r\n", "\n").replace("\n", r"\n").replace('"','""')
        prop_desc_fixed = prop_desc.replace('\r\n','\n').replace('\n', r'\n').replace('"','""')
        writer.writerow([contract_id, property_id, code_fixed, prop_desc_fixed, ground_truth])

print(f"File sistemato salvato come: {FIXED_FILE}")

df = pd.read_csv(FIXED_FILE, sep=",", quotechar='"', engine="python", index_col=False)

required_cols = {"contract_id", "property_id", "solidity_code", "property_description", "ground_truth"}
if not required_cols.issubset(df.columns):
    raise ValueError(f"Input CSV must have columns: {required_cols}")

df_sampled = df  # Usa tutto il dataset

# ----------------------------
# PROMPT TEMPLATE
# ----------------------------

PROMPT_TEMPLATE = """You are an expert in Solidity smart contracts and formal verification.
You will be given:
1. A Solidity smart contract
2. A property to verify on the contract, expressed in natural language.
Your task:
- Analyze the contract
- Determine whether the contract satisfies the given property
- If you are not sure, respond "UNKNOWN"

Think step by step about whether the property is satisfied.
Do NOT include your reasoning in the output; only use it to determine the answer.

Always respond ONLY in the following format:
ANSWER: [TRUE | FALSE | UNKNOWN]
EXPLANATION: <brief explanation citing relevant lines or functions>
COUNTEREXAMPLE: <if ANSWER=FALSE, provide one; otherwise write "N/A">
---
Smart Contract:
{code}
Property:
{property_desc}"""

def clean_solidity_code(code: str) -> str:
    code_with_newlines = code.replace("\\n", "\n")
    return "\n".join(
        line for line in code_with_newlines.splitlines()
        if "/// @custom:version" not in line
    )

def build_prompt(code, property_desc):
    code_cleaned = clean_solidity_code(code)
    return PROMPT_TEMPLATE.format(code=code_cleaned, property_desc=property_desc)

# ----------------------------
# LLM QUERY FUNCTION (Claude)
# ----------------------------

def query_claude(prompt):
    if USE_API:
        response = client.messages.create(
            model=MODEL_NAME,
            max_tokens=MAX_TOKENS,
            temperature=TEMPERATURE,
            messages=[{"role": "user", "content": prompt}]
        )
        return response.content[0].text.strip()
    else:
        return "ANSWER: UNKNOWN\nEXPLANATION: (simulation mode)\nCOUNTEREXAMPLE: N/A"

# ----------------------------
# PARSE LLM OUTPUT
# ----------------------------

def parse_response(text):
    match = re.search(
        r"ANSWER:\s*(.*?)\s*EXPLANATION:\s*(.*?)\s*COUNTEREXAMPLE:\s*(.*)",
        text,
        re.DOTALL | re.IGNORECASE
    )
    if match:
        answer = match.group(1).strip().upper()
        explanation = match.group(2).strip()
        counterexample = match.group(3).strip()
    else:
        answer, explanation, counterexample = "PARSE_ERROR", text.strip(), "N/A"
    return answer, explanation, counterexample

# ----------------------------
# Sanitizzazione CSV
# ----------------------------

def sanitize_for_csv(text):
    if not isinstance(text, str):
        return text
    text = text.replace('"', '""')
    text = re.sub(r"\r?\n", r"\\n", text)
    return text

# ----------------------------
# PROCESS DATASET
# ----------------------------

results = []
for idx, row in df_sampled.iterrows():
    prompt = build_prompt(str(row["solidity_code"]), row["property_description"])
    print(prompt)  # per verificare il prompt
    response_text = query_claude(prompt)
    time.sleep(0.2)

    answer, explanation, counterexample = parse_response(response_text)

    results.append({
        "contract_id": row["contract_id"],
        "property_id": row["property_id"],
        "ground_truth": row["ground_truth"],
        "llm_answer": answer,
        "llm_explanation": explanation,
        "llm_counterexample": counterexample,
        "raw_output": response_text
    })

results_df = pd.DataFrame(results)

results_df["llm_explanation"] = results_df["llm_explanation"].apply(sanitize_for_csv)
results_df["llm_counterexample"] = results_df["llm_counterexample"].apply(sanitize_for_csv)
results_df["raw_output"] = results_df["raw_output"].apply(sanitize_for_csv)

results_df.to_csv(OUTPUT_FILE, index=False, quoting=csv.QUOTE_ALL)

print(f"Results saved to {OUTPUT_FILE}")
