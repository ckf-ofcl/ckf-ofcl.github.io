# 算取かるた連盟システム

## 運用原則
- 主催者はGitHubアカウントで認証し、GitHub Issue Formsから登録・報告・訂正を提出する。
- 競技者アカウント、会員制度、主催者の事前登録・認可、連盟による手動承認は設けない。
- 競技者氏名、競技者番号、段位、ポイント、試合成績、主催者のGitHubユーザー名、受付Issueは公開される。
- パスワード、認証コード、秘密鍵はフォームに入力しない。GitHub認証はGitHubに委ねる。

## 競技記録
- 1試合は2人、通常5戦。各戦の両者の取得枚数の合計は9枚。
- 5戦の総得点は45点。したがって通常の得点記録では同点は数学的に発生しない。
- 開催日と日本標準時の開始時刻で試合順を決める。
- 試合結果の訂正・取消は元の主催者本人のみが提出できる。
- 競技者情報の訂正は主催者が行う。

## 段位
- 初段未取得者は零段。
- 累積ポイント基準は `scripts/ckf.py` の `LIMITS` が正本。
- 5試合連続0ポイントで1段降段し、零段未満にはならない。
- 降段後の再昇段には、降段した段位から次段位までの基準差分を新たに獲得する。
- 成績訂正・取消後は有効試合を時系列順に全件再計算する。
- 通常の降段では過去に正当に取得した証明書を無効にしない。成績訂正で取得事実が成立しなくなった場合は無効化する。

## データ
- `data/competitors.json`：競技者情報・段位・ポイント
- `data/matches.json`：試合成績
- `data/certificates.json`：証明書
- `data/events.json`：変更履歴
- `data/processed.json`：Issue二重処理防止・通知再試行
- Gitのコミット履歴も変更履歴として保持する。

## 自動処理
- `.github/workflows/ckf-system.yml` がIssue受付、定期再照合、検証、Pages公開を行う。
- 未処理Issueは30分ごとに再確認する。
- Actions concurrencyによりデータ更新を直列化する。
- GitHub Actionsの `GITHUB_TOKEN` のみを使い、独自認証サーバーは設けない。

## 検証
`python -m pip install -r requirements.txt` の後、以下を実行する。

```sh
python scripts/ckf.py test
python scripts/ckf.py validate
python scripts/ckf.py build
```
