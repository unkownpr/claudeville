# Claudeville

Claudeville simulates a small town whose residents live on Claude. It is a fork of
[AlexHarn/claudeville](https://github.com/AlexHarn/claudeville), which is itself a fork of
Stanford's [Generative Agents](https://github.com/joonspk-research/generative_agents)
(`joonspk-research/generative_agents`). The residents think and act through the
Claude Agent SDK (`claude-agent-sdk`) and speak Turkish.

What this fork adds:

- **Emotions and relationships** via [limbic](https://github.com/fistu4088/limbic): fading emotions,
  a drifting mood, loneliness/boredom, and per-person affection, trust and resentment.
- **Bodily needs**: hunger, fatigue and bladder that rise with simulated time and can interrupt what a resident is doing.
- **Money**: wages, a daily allowance, rent, and paid meals at cafes, pubs and shops.
- **Dreams**: residents dream when they fall asleep.
- **Çınarlı**: a small Turkish town (bakery, grocery, pharmacy, hardware store, restaurant, tea house,
  school, dormitory, houses) with residents who have jobs, shifts and shop counters.
- **Visitor mode**: from the "Kasabaya gir" panel you can talk to a resident, give money, order at a
  counter and announce or cancel a town event.
- **Diaries**: every resident writes one diary entry each night, readable on the page.
- **Local model**: the residents can run on a local OpenAI-compatible model instead of Claude.
- **Night skip**: when everyone is asleep, the simulation jumps ahead to just before the first wake-up.

Everything runs locally in Docker. Single user, no accounts.

## Requirements

- Docker with `docker compose`.
- A Claude credential, put in `.env` (the bundled `claude` CLI reads it from the environment):
  a token from `claude setup-token` as `CLAUDE_CODE_OAUTH_TOKEN`, or an `ANTHROPIC_API_KEY`.

## Run

```bash
cp .env.example .env      # then fill in your credential
docker compose build
docker compose run --rm --service-ports claudeville
```

Open http://localhost:8000/simulator_home.

In the start panel pick **Sakinler** (`6 kişi: Çınarlı` is the default, `16 kişi: tam kasaba, yavaş`;
the two Smallville sets with 3 and 10 residents are marked `eski`), set **Harcama limiti ($)** and press **Başlat**.
Opening the page costs nothing: no Claude call is made until you press Başlat.
While it runs the panel shows **Harcanan** (spent) against the limit; **Limiti güncelle** raises it,
and the button turns into **Durdur** to stop. The top bar has Oynat (play), Duraklat (pause),
Sonraki eyleme geç (next action) and a Hız (speed) slider.

## Model and cost

| Variable | Default | Meaning |
|---|---|---|
| `CLAUDEVILLE_MODEL` | `sonnet` (compose) | Model for all calls. `haiku` is the cheap choice. |
| `CLAUDEVILLE_BUDGET_USD` | `1` (compose) | Spend limit at startup; the panel's limit replaces it. Calls stop when reached. |
| `CLAUDEVILLE_BUDGET_MAX_USD` | `20` | Highest limit the panel accepts. |
| `CLAUDEVILLE_SERVE` | `1` | `0` switches to the terminal CLI. |

Rough measurement, an estimate and not a guarantee: 3 residents for about 3 simulated hours on
`haiku` cost about $1.1. 10 residents cost roughly 3-5 times that. Costs depend on the model and on
how the day unfolds.

## Yerel model (MLX-Serve)

Instead of Claude, the residents can run on a local OpenAI-compatible model through
MLX-Serve on Apple Silicon (install `MLX-Serve.app` into `/Applications`
and download the model once). The server runs on the host, not in Docker.

1. `make yerel` starts MLX-Serve on `127.0.0.1:11234` if it is not up (log:
   `~/.cache/claudeville/mlx-serve.log`) and waits up to 60 s.
2. Put these in `.env` (the default provider is `claude`; see `.env.example`):
   ```
   CLAUDEVILLE_LLM_PROVIDER=openai
   CLAUDEVILLE_LLM_BASE_URL=http://host.docker.internal:11234/v1
   CLAUDEVILLE_LLM_MODEL=mlx-community/Qwen3.5-9B-4bit
   CLAUDEVILLE_LLM_CTX=16384
   CLAUDEVILLE_LLM_CONCURRENCY=4
   ```
3. `make llm-olc` probes the server (model present, context length, one structured warm-up call).
   Expect a single call to take about 2 s on the measured machine; much slower means the model is
   swapping or the context is too large.

On this path every call is stateless: a system message (rules, who the resident is, what they
remember) plus the prompt, answered under a JSON schema; there is no session and no compaction.
The spend limit applies to Claude only.

**When the model is off.** Başlat checks the model first: if it is unreachable, too small for
`CLAUDEVILLE_LLM_CTX` or cannot answer under a schema, nothing starts and the panel shows a Turkish
message (HTTP 503). If it goes away during a run, five timeouts or connection failures in a row pause
the run: the panel says the model is not answering, the clock stops, and the server probes the model
(five tries, three seconds apart) at every batch. When it answers again the simulation continues from
where it stopped. Nothing is lost: a failed call leaves the resident's action, the visitor's lines and
their notes as they were.

## Çınarlı

The default town. Pick **6 kişi: Çınarlı** (fast, a good first run) or **16 kişi: tam kasaba, yavaş**
in the start panel. The places are Has Fırın (bakery), Şen Bakkal (grocery), Ak Eczane (pharmacy),
Öz Nalbur (hardware store), Gül Lokanta (restaurant), Çınaraltı Kıraathane (tea house), Arasta (the
square), Çınarlı Okulu (school), Öğrenci Yurdu (dormitory) and the family houses. Every resident has a
job, and a job is a list of shifts (a place, hours and weekdays): they are at that place during the shift
and earn their wage by being there; some jobs have no shifts (a retired teacher). A venue with a counter
(for example the bakery, the grocery and the tea house) belongs to its owner: what a guest eats or buys there is billed at the
venue's price and goes to the owner, while the owner and the shift staff eat free. Every resident also
pays rent and gets a daily income, so wallets move with the day.

The town is saved every simulated hour, at the day change and on Durdur. After a container restart the
town continues where it stopped (a conversation open at that moment ends there). To start over, tick
**Yeni kasaba** before Başlat: the old town stays on disk in its own folder and a new one opens.

## Visitor panel

The **Kasabaya gir** panel talks to the town from outside the map. You carry a wallet of 1000 TL per run.

- **Konuş**: write up to 200 characters to a resident (a resident can hold two unanswered lines).
  The answer comes back in the feed within a few steps; a sleeping resident wakes up for it.
- **Para ver**: give a whole number of TL to a resident; it leaves your wallet and goes into theirs.
- **Sipariş**: order a meal, a snack, a drink or a purchase at a counter or table venue. You pay the
  venue's price; at a counter it goes to the owner.
- **Olay duyur** / **Olay iptal**: announce a town event (up to 200 characters, an optional place and
  time, at most two open at once). Every resident hears about it and the ones awake notice it within
  about ten simulated minutes; cancelling takes it back.

Everything you do is listed in the feed, and your wallet and open events are restored after a restart.

## Diaries

Each night, when a resident goes to bed, they write one first-person Turkish diary entry (four to seven
sentences) about their day. If the model fails, the call is repeated up to three times and then a plain
fallback line is stored; the night is not skipped while an entry is owed. The next day the resident
remembers yesterday's entry. Entries live in `<run>/personas/<name>/bootstrap_memory/diary.json`,
the panel's **Günlük** section shows them, and `/api/diary/?name=<resident>&limit=<n>` returns them
(newest first, `limit` optional, `404` for an unknown name).

## Trying a real model

The automated tests run the whole town against a scripted model. Only a real model shows whether the
town is livable, so run this by hand once after changing the model, the prompts or the machine.

1. `make yerel`, then `make llm-olc` (at least four of its five answers must be valid JSON).
2. Set the `.env` lines above and start the app (`docker compose run --rm --service-ports claudeville`).
3. Warm-up, no bar: pick `6 kişi: Çınarlı`, press Başlat and let a few simulated hours run. Look for
   tracebacks in the console and for residents standing still.
4. Measured run: tick **Yeni kasaba**, pick `16 kişi: tam kasaba, yavaş`, press Başlat and run at least
   one full simulated day, so every resident goes to bed. While it runs, talk to one resident, give
   money to another and order at a counter. Then stop the container and start it again.
5. The run passes when all of these hold:
   - at most 20 wall-clock minutes per simulated daytime hour (16 residents, concurrency 4);
   - unusable answers at most 10 % of the calls (a step answered without a usable action, or a row
     with `ok: false` in `<run>/llm_calls.jsonl`);
   - no timeouts (`llm_calls.jsonl` has no row with `error: timeout`);
   - your line gets a Turkish answer within three steps;
   - the money you gave and the order you placed show in the feed;
   - no traceback in the console;
   - after the restart the town continues at the same step and time;
   - every resident has exactly one diary entry for the night.

If a bar is missed, `<run>/llm_calls.jsonl` has one line per call (resident, kind, milliseconds, ok,
error, tokens; never the prompt or the answer) to see which resident or kind slowed it down.

## CLI mode

`CLAUDEVILLE_SERVE=0 docker compose run --rm --service-ports claudeville` starts the terminal menu
instead of the web start gate. Type `run N` to simulate N steps.

## Replay (no Claude)

`make replay` plays back a recorded run through the same UI without calling Claude, at
http://127.0.0.1:8765/simulator_home (stop with `docker rm -f <project>-replay`, where `<project>` is the checkout directory name).
It needs a recorded run in `environment/frontend_server/storage/runs`; see the `REPLAY_*` variables in the `Makefile`.

## Development

```bash
make test   # unit tests (in Docker)
make olc    # quick check: syntax + ruff on changed files
make qa     # full gate: syntax, ruff, tests
```

## Security

The web UI binds to `127.0.0.1` only (`docker-compose.yml`). It has no authentication and spends
your Claude budget, so do not expose it to the internet.

## Attribution

Tiles and characters come from the "Cute RPG World" pack by PixyMoon. Its license requires
attribution to the author (PixyMoon) and the pack name.

## License

Apache-2.0, see [LICENSE](LICENSE). Based on Generative Agents by Joon Sung Park et al. (Stanford);
please cite the original paper if you use this for research. Emotions use limbic (MIT).

---

## Türkçe

Claudeville, Claude ile yaşayan Türkçe konuşan kasaba sakinlerini simüle eder. Stanford'un
Generative Agents projesinin (AlexHarn/claudeville üzerinden) fork'udur. Sakinlerin duyguları ve
ilişkileri (limbic), ihtiyaçları (açlık, yorgunluk, tuvalet), parası, rüyaları vardır; ziyaretçi
olarak onlara mesaj yazabilirsin; herkes uyuyunca gece atlanır.

Bu fork'un eklediği büyük parçalar: Çınarlı kasabası (6 ya da 16 sakin; fırın, bakkal, eczane, nalbur,
lokanta, kıraathane, okul, yurt; meslekler, vardiyalar ve tezgâhlar), "Kasabaya gir" paneli (konuş, para
ver, sipariş ver, olay duyur ya da iptal et; her koşuda 1000 TL cüzdan), her gece her sakinin yazdığı
günlük (panelde "Günlük" bölümü, `/api/diary/`) ve Claude yerine yerel model (`make yerel`, `make llm-olc`,
`.env` içinde `CLAUDEVILLE_LLM_PROVIDER=openai`). Yerel model kapalıysa Başlat reddedilir; koşu
ortasında kapanırsa simülasyon duraklar, model dönünce kaldığı yerden sürer. Konteyner yeniden
başlayınca kasaba kaldığı yerden devam eder; sıfırdan başlamak için Başlat'tan önce **Yeni kasaba**'yı
işaretle. Gerçek modeli denemek için yukarıdaki "Trying a real model" adımlarını izle: önce 6 sakinle
çıtasız ısınma, sonra 16 sakinle ölçülü koşu.

Kurulum: Docker gerekir. `cp .env.example .env`, içine `claude setup-token` çıktısını
(`CLAUDE_CODE_OAUTH_TOKEN`) ya da `ANTHROPIC_API_KEY` yaz, sonra:

```bash
docker compose build
docker compose run --rm --service-ports claudeville
```

http://localhost:8000/simulator_home adresini aç; Sakinler (6, 16, eski 3 ve 10) ve Harcama limitini seçip
**Başlat**'a bas. Sayfayı açmak kredi harcamaz, Başlat'tan sonra harcar. Maliyet tahminidir:
3 sakin, yaklaşık 3 simülasyon saati, `haiku` ile ~1,1 $; 10 sakin kabaca 3-5 katı.
Yalnız localhost'a bağlanır, kimlik doğrulama yoktur; internete açma.
