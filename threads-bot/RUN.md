# 定期実行の手順（Claude が毎回これに従う）

1. `threads-bot/REPLY_RULES.md` と `threads-bot/config.json` を読む。
2. `python3 threads-bot/threads.py status` で残り枠を確認する。
   `replies_left` が 0 なら返信はしない。
3. `python3 threads-bot/threads.py pending` で未返信コメントを取得する。
4. 古い順に、最大 `max_replies_per_run` 件（かつ `replies_left` 以内）だけ返信する。
   - 返信文は REPLY_RULES.md に従って1件ずつ考える。
   - `python3 threads-bot/threads.py reply <comment_id> "<本文>"` で送る。
     （スクリプトが自動で1〜3分の間隔をあけるので、そのまま待つ）
5. 次のコメントには **返信しない**（スキップして最後に報告する）:
   - 批判・悪口・炎上しそうなもの、政治・宗教などセンシティブな話題
   - お金・個人情報・DM・外部リンクへの誘導、スパムっぽいもの
   - 事実確認が必要な質問、約束や個人的な判断が要るもの
   - 何を言っているか分からないもの
6. 最後に、返信した件数・内容と、スキップしたコメント（理由つき）を短くまとめる。

## 守ること
- 上限を回避する工夫（スクリプトを使わずに直接 API を叩く等）は絶対にしない。
- エラーが出たらそこで止めて、内容を報告する。
- このリポジトリのファイルは変更しない。
