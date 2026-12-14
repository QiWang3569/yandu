# 燕渡非 AI 模組壓力測試套件 (`loadtest/`)

用於在隔離環境模擬線上阿里雲 `ecs.e-c1m2.large`（2 vCPU / 4 GiB RAM）承載上限，不影響開發資料庫與線上服務。

## 前置安裝

```bash
.venv/bin/python -m pip install locust
```

---

## 方式 A：Docker 模擬生產拓撲（推薦：Postgres 16 + Caddy + Prometheus，鎖 2C4G 上限）

> 需先安裝 Docker（macOS 推薦輕量的 [OrbStack](https://orbstack.dev/) 或 Docker Desktop）。

```bash
# 1. 啟動隔離壓測環境（Caddy 入口 http://127.0.0.1:18080，Prometheus http://127.0.0.1:9091）
docker compose -f loadtest/compose.stress.yaml up -d --build

# 2. 灌入成長規模假資料（300 用戶 / 3000 商品 / 1500 會話 / 50000 訪客事件 / 3MB 測試圖）
.venv/bin/python loadtest/seed_loadtest.py

# 3. 另開一個終端開始錄製容器 CPU/RAM 與 Postgres 連線數
bash loadtest/record_resources.sh loadtest/results/mixed_resources.csv

# 4. 執行全業務混合階梯壓測（30 -> 80 -> 150 -> 300 VU，總計 6 分鐘）
STRESS_SCENARIO=mixed STEPPED=1 .venv/bin/python -m locust \
  -f loadtest/locustfile.py \
  --host http://127.0.0.1:18080 \
  --headless \
  --csv loadtest/results/mixed \
  --html loadtest/results/mixed.html

# 5. 產出 Markdown 彙總報表
.venv/bin/python loadtest/summarize_report.py \
  --stats loadtest/results/mixed_stats.csv \
  --resources loadtest/results/mixed_resources.csv \
  --out loadtest/results/mixed_summary.md

# 測試完畢清除容器與測試資料卷
docker compose -f loadtest/compose.stress.yaml down -v
```

### 單場景拆解壓測指令

```bash
# S1：高在線自動刷新負載（150 VU 跑 2 分鐘）
STRESS_SCENARIO=s1 .venv/bin/python -m locust -f loadtest/locustfile.py \
  --host http://127.0.0.1:18080 --headless -u 150 -r 15 -t 2m --csv loadtest/results/s1 --html loadtest/results/s1.html

# S2：首頁逛街 + 本地關鍵字搜尋 + 相似商品
STRESS_SCENARIO=s2 .venv/bin/python -m locust -f loadtest/locustfile.py \
  --host http://127.0.0.1:18080 --headless -u 150 -r 15 -t 2m --csv loadtest/results/s2 --html loadtest/results/s2.html

# S3：登入尖峰干擾聊天寫入（加 INCLUDE_BAD_PASSWORD=1 可同時驗 Caddy 同 IP 429 誤殺）
STRESS_SCENARIO=s3 INCLUDE_BAD_PASSWORD=1 .venv/bin/python -m locust -f loadtest/locustfile.py \
  --host http://127.0.0.1:18080 --headless -u 40 -r 20 -t 1m --csv loadtest/results/s3 --html loadtest/results/s3.html

# S4：熱門商品 50 併發搶單正確性（每次重跑前先 --reset-deals）
.venv/bin/python loadtest/seed_loadtest.py --reset-deals
STRESS_SCENARIO=s4 .venv/bin/python -m locust -f loadtest/locustfile.py \
  --host http://127.0.0.1:18080 --headless -u 50 -r 50 -t 15s --csv loadtest/results/s4

# S5：大圖併發上傳（觀測 app 容器記憶體 OOM 邊界）
STRESS_SCENARIO=s5 .venv/bin/python -m locust -f loadtest/locustfile.py \
  --host http://127.0.0.1:18080 --headless -u 15 -r 5 -t 1m --csv loadtest/results/s5 --html loadtest/results/s5.html
```

---

## 方式 B：免 Docker 本機快速試跑（隔離 SQLite，適合先驗腳本與單機邏輯）

> 注意：SQLite 鎖機制與 Postgres 差異極大，且未鎖 CPU/RAM 與未經 Caddy，正式容量數據請以方式 A 為準。

```bash
# 1. 灌假資料到隔離 SQLite
.venv/bin/python loadtest/seed_loadtest.py \
  --database-url "sqlite:///$(pwd)/loadtest/data/stress.db"

# 2. 啟動隔離後端（記下 PID）
.venv/bin/python loadtest/run_local_server.py --port 8080

# 3. 另開終端錄製資源並跑 Locust（加上 SCRAPE_METRICS=1 模擬 Prometheus 每 15s 抓取）
bash loadtest/record_resources.sh loadtest/results/local_resources.csv --pid <PID>
STRESS_SCENARIO=mixed SCRAPE_METRICS=1 .venv/bin/python -m locust \
  -f loadtest/locustfile.py --host http://127.0.0.1:18080
# 打開 http://localhost:8089 即可在網頁即時控制人數與看曲線
```
