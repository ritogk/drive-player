# drive-player

車載動画にGPS・加速度データを連動させたテレメトリオーバーレイプレーヤー。
加速度データに基づく映像の傾き・移動エフェクトで荷重移動を体感できる。

## アプリケーションフロー

```mermaid
graph TD
    A[動画ファイル .MOV] --> D[Vite Dev Server]
    B[gps_kasokudo.json] --> D
    D --> E[AccelPlayer.vue]
    E --> F[動画再生]
    E --> G[テレメトリ表示]
    E --> H[G-forceエフェクト]

    G --> G1[ミニマップ]
    G --> G2[Gメーター]
    G --> G3[速度・座標]

    H --> H1[translate 横G→左右 / 縦G→上下]
    H --> H2[rotate 横G→ロール / 縦G→ピッチ]
    H --> H3[scale 黒縁防止拡大]

    I[render_gforce.py] --> J[OpenCV フレーム変換]
    J --> K[ffmpeg 音声合成]
    K --> L[output.mp4]
```

## ローカル環境構築手順

```bash
# 依存パッケージインストール
npm install

# 開発サーバー起動
npx vite --host 0.0.0.0 --port 5173
```

http://localhost:5173 でアクセス。

動画ファイル（`mikawawan_skyline.mov`）とGPSデータ（`gps_kasokudo.json`）をプロジェクトルートに配置すること。

## 動画書き出し（Python）

G-forceエフェクト付き動画を書き出す。

```bash
python -m venv .venv
source .venv/bin/activate
pip install opencv-python-headless numpy

python render_gforce.py                    # mikawawan_skyline.mov → output.mp4
python render_gforce.py input.mov out.mp4  # ファイル指定
```

## 技術スタック

- **フロントエンド**: Vue.js + TypeScript + Vite
- **動画書き出し**: Python + OpenCV + ffmpeg
