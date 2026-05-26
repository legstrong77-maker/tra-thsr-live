# tra-thsr-live · 台鐵 / 高鐵即時資訊

整合 [TDX 運輸資料流通服務](https://tdx.transportdata.tw/) 軌道 API，提供時刻表、座位狀態、票價、誤點、地圖等查詢，並在本機版加退票釋出監控與桌面通知。

**一份程式碼跑兩種模式**：

| 模式 | 用途 | 入口 |
|---|---|---|
| 本機 Python server | 個人完整使用（含背景監控 / 退票通知） | `python app.py` |
| Vercel Serverless | 部署成公開網站讓任何人查 | `vercel deploy` |

---

## 功能總覽

### 兩種模式都有
- 台鐵 OD 區間時刻表（每 4 小時更新）+ 票價 + 下一班高亮
- 台鐵單站到離站動態（延遲約 2 分鐘）
- 台鐵全網誤點排行
- 台鐵車次完整停靠站抽屜 + 即時位置
- 高鐵對號座剩餘狀態（每 10 分鐘更新）
- 高鐵 OD 票價
- 全台地圖 257 個站點 + 20 條鐵道路線
- CSV 匯出 / 暗色模式 / 常用路線收藏 / 鍵盤快捷鍵

### 僅本機版（serverless 環境跑不了背景執行緒）
- 退票釋出即時偵測 + 桌面通知
- 車次誤點變化通知

---

## 本機執行

需要 Python 3.10+，**零依賴**（純 stdlib）：

```powershell
python app.py
```

打開 <http://localhost:8787> → 右上「設定金鑰」填 TDX 金鑰。

---

## Vercel 部署

### 一、申請 TDX 金鑰
1. <https://tdx.transportdata.tw/register> 註冊免費帳號
2. 會員中心拿 Client Id / Secret

### 二、Import 到 Vercel
1. <https://vercel.com/new> 連 GitHub 選這個 repo → Import
2. **Environment Variables** 加兩個：
   - `TDX_CLIENT_ID` = 你的 Client Id
   - `TDX_CLIENT_SECRET` = 你的 Client Secret
3. Deploy

Vercel 會自動偵測 Python runtime，build 完拿到 `https://你的專案.vercel.app`。

### 三、CLI 部署（可選）
```bash
npm i -g vercel
vercel login
vercel        # preview deployment
vercel --prod # production
```

---

## 專案結構

```
.
├── api/index.py        # Vercel serverless handler（所有 /api/* 都進這）
├── public/index.html   # 前端單頁應用（同時被本機 server 和 Vercel 服務）
├── tdx_client.py       # TDX OAuth2 + API client + TTL cache
├── tra_service.py      # 台鐵：時刻 / Liveboard / 誤點 / 票價 / 車次詳情 / 路線形狀
├── thsr_service.py     # 高鐵：剩餘座位 / 票價
├── watcher.py          # 監控引擎（只在本機 app.py 跑，Vercel 不會載）
├── app.py              # 本機 HTTP server（含 watcher 啟動）
├── vercel.json         # Vercel routing
├── requirements.txt    # 留空，僅標記為 Python 專案
└── .gitignore          # 排除 config.json 等敏感檔
```

---

## 為什麼座位這麼有限

台鐵未公開「車廂剩多少位」「座號是否售出」這類粒度的資料 — 連台鐵自家訂票系統都是售票成功後才告知乘客車廂與座位。所有合法管道下，能取得「座位數狀態」的只有高鐵對號座 API（每 10 分鐘更新）。

爬 `railway.gov.tw` 剩餘座位頁面在技術上不可行（reCAPTCHA v3）且該頁面也只回「全程有座 / 無座」非具體張數，亦違反服務條款。

---

## 資料來源

- TDX 軌道 v3 API（TRA）+ v2 API（THSR）
- 地圖底圖：OpenStreetMap

授權：MIT
