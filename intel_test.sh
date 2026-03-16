#!/bin/bash
set -e

# Configuration
export LM_ARENA_DB="intel_research.db"
export KIMI_API_KEY="sk-kimi-B26mYCvYB193k6a8QtKKJUTMV2tOiaWsKRhyev9uKY287xnc2TqF30eyAeGiQR0C"

# 1. Initialize
python3 -m lm_arena_research init-db

# 2. Setup session and hypothesis
python3 -m lm_arena_research new-session --name "Intel Foundry Analysis" --description "Researching 2027 breakeven possibility"
python3 -m lm_arena_research new-hypothesis --session-id 1 --text "Intel Foundry will likely achieve breakeven by 2027 due to 18A ramp and cost cuts."

# 3. Add prompt
PROMPT="Will Intel Foundry achieve breakeven by 2027? Analyze based on current 18A node progress, cost structure, and competitive landscape."
python3 -m lm_arena_research add-prompt --session-id 1 --text "$PROMPT" --category "investment-research"

# 4. Mock responses (since we are testing the engine flow)
# In a real scenario, the user would use 'arena-capture' here.
cat > response_a.txt <<'EOF'
Intel Foundry is on a path to reach breakeven by 2027. Key drivers include:
1. **Intel 18A Success**: The 18A node is the linchpin. Early internal and external tape-outs suggest yields are improving.
2. **Cost Restructuring**: Significant head-count reduction and operational streamlining are lowering the operational expense base.
3. **Internal Volume**: As Intel's own products move to its internal foundry model, utilization rates will rise.

Risks include TSMC's continued dominance and potential delays in advanced packaging.
EOF

cat > response_b.txt <<'EOF'
Achieving breakeven by 2027 is highly ambitious for Intel Foundry. 
While 18A progress is positive, the capital intensity remains extreme. 
Competitive pressure from TSMC and Samsung in the 2nm class will likely keep margins thin.
Furthermore, winning major external foundry customers (like Apple or Nvidia) is still a work in progress. 
A 2028-2029 timeline is more realistic for full operational breakeven.
EOF

python3 -m lm_arena_research add-response --prompt-id 1 --model "Model A (Bullish)" --text "$(cat response_a.txt)"
python3 -m lm_arena_research add-response --prompt-id 1 --model "Model B (Skeptical)" --text "$(cat response_b.txt)"

# 5. Compare using Kimi API
echo "Running comparison with Kimi judge..."
python3 -m lm_arena_research compare-prompt --prompt-id 1

# 6. Refine hypothesis
echo "Generating refinement suggestions..."
python3 -m lm_arena_research refine-hypothesis --hypothesis-id 1

# 7. Export summary
echo "Exporting session summary..."
python3 -m lm_arena_research export-session --session-id 1 -o intel_report.md

echo "Done! Check intel_report.md"
