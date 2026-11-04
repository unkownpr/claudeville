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
- **Visitor mode**: talk to any resident from the "Kasabaya gir" panel; they answer on their next step.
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

In the start panel pick **Sakinler** (3 or 10 residents), set **Harcama limiti ($)** and press **Başlat**.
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

`AGENTS.md` holds the project's working rules.

## Security

The web UI binds to `127.0.0.1` only (`docker-compose.yml`). It has no authentication and spends
your Claude budget, so do not expose it to the internet.

## License

Apache-2.0, see [LICENSE](LICENSE). Based on Generative Agents by Joon Sung Park et al. (Stanford);
please cite the original paper if you use this for research. Emotions use limbic (MIT).

---

## Türkçe

Claudeville, Claude ile yaşayan Türkçe konuşan kasaba sakinlerini simüle eder. Stanford'un
Generative Agents projesinin (AlexHarn/claudeville üzerinden) fork'udur. Sakinlerin duyguları ve
ilişkileri (limbic), ihtiyaçları (açlık, yorgunluk, tuvalet), parası, rüyaları vardır; ziyaretçi
olarak onlara mesaj yazabilirsin; herkes uyuyunca gece atlanır.

Kurulum: Docker gerekir. `cp .env.example .env`, içine `claude setup-token` çıktısını
(`CLAUDE_CODE_OAUTH_TOKEN`) ya da `ANTHROPIC_API_KEY` yaz, sonra:

```bash
docker compose build
docker compose run --rm --service-ports claudeville
```

http://localhost:8000/simulator_home adresini aç; Sakinler (3/10) ve Harcama limitini seçip
**Başlat**'a bas. Sayfayı açmak kredi harcamaz, Başlat'tan sonra harcar. Maliyet tahminidir:
3 sakin, yaklaşık 3 simülasyon saati, `haiku` ile ~1,1 $; 10 sakin kabaca 3-5 katı.
Yalnız localhost'a bağlanır, kimlik doğrulama yoktur; internete açma.
