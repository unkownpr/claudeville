# Claudeville

Claudeville simulates a small town whose residents live on Claude. It is a fork of
[AlexHarn/claudeville](https://github.com/AlexHarn/claudeville), which is itself a fork of
Stanford's [Generative Agents](https://github.com/joonspk-research/generative_agents)
(`joonspk-research/generative_agents`). The residents think and act through the
Claude Agent SDK (`claude-agent-sdk`) and speak Turkish.

What this fork adds:

- **Emotions and relationships** via [limbic](https://github.com/fistu4088/limbic): fading emotions,
  a drifting mood, loneliness/boredom, and per-person affection, trust and resentment. In Çınarlı the
  day itself moves feelings (being late for a shift, rain outdoors, a broken promise, a gift) and a grudge
  keeps a resident from walking up to someone for a while; it fades with time and kind contact. The diary
  can hand a feeling on to the next morning.
- **Bodily needs**: hunger, fatigue and bladder that rise with simulated time and can interrupt what a resident is doing.
- **Money**: wages, a daily allowance, rent, and paid meals at cafes, pubs and shops.
- **Dreams**: residents dream when they fall asleep.
- **Çınarlı**: a small Turkish town (bakery, grocery, pharmacy, hardware store, restaurant, tea house,
  school, dormitory, houses) with residents who have jobs, shifts and shop counters.
- **Visitor mode**: from the "Kasabaya gir" panel you can talk to a resident, give money, order at a
  counter and announce or cancel a town event.
- **Diaries**: every resident writes one diary entry each night, readable on the page.
- **Memory, hearsay and doubt**: residents recall what matters to the moment, know who told them what,
  and believe it only as far as they trust the teller. See "Memory, hearsay and doubt" below.
- **Experiment desk**: show something to chosen residents only and watch how the news travels.
- **Weather and holidays**: each day has a season, a weather and sometimes a public holiday.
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

The model settings (provider, Claude model, local server address, local model name, context,
concurrency) can also be set from the ⚙ menu on the page. The variables above and in the local-model
section are only the defaults; what the menu sends with Başlat replaces them for that run, and the
choice is kept in the browser. Changing the provider or the Claude model needs the run stopped
(Durdur first); the residents reopen their sessions from their saved memory on the next step.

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
   CLAUDEVILLE_LLM_MODEL=mlx-community/Huihui-gemma-4-12B-it-qat-q4_0-unquantized-abliterated-5bit-msq
   CLAUDEVILLE_LLM_CTX=16384
   CLAUDEVILLE_LLM_CONCURRENCY=4
   ```
3. `make llm-olc` probes the server (model present, context length, one structured warm-up call).
   Expect a single call to take about 8 s on the measured machine (the faster `mlx-community/Qwen3.5-9B-4bit` takes about 1.5 s but its Turkish is weaker); much slower means the model is
   swapping or the context is too large.

On this path every call is stateless: a system message (rules, who the resident is, what they
remember) plus the prompt, answered under a JSON schema; there is no session and no compaction.
The spend limit applies to Claude only.

**The clock follows the model.** A slow model never makes a resident act on a stale world: once a
resident has waited `CLAUDEVILLE_THINK_LAG_STEPS` steps (default 12, two sim minutes) for an answer,
the simulation holds its clock until an answer comes. The page slows the walk before that point, so it
never freezes; the speed you choose is the most it plays, and the top bar shows the real speed while the
model catches up (`5x → 1,8x · model bekleniyor`). With one call at a time, a visitor's line, a talk or
something the owner did goes to the model before a waking resident, and that before routine decisions.

**When the model is off.** Başlat checks the model first: if it is unreachable, too small for
`CLAUDEVILLE_LLM_CTX` or cannot answer under a schema, nothing starts and the panel shows a Turkish
message (HTTP 503). If it goes away during a run, five timeouts or connection failures in a row pause
the run: the panel says the model is not answering, the clock stops, and the server probes the model
(five tries, three seconds apart) at every batch. When it answers again the simulation continues from
where it stopped. Nothing is lost: a failed call leaves the resident's action, the visitor's lines and
their notes as they were.

On Claude the same five failures in a row (a wrong key or a lost connection included) also pause the
run, so simulated hours are not spent on failed calls. Rate-limit and overload answers (429, 529) are
only load and do not count. The pause stops the run and the panel shows Başlat again; there is no free
probe for Claude, so fix the key or the connection and press Başlat once.

## Several models: profiles and a model per resident

The settings menu (⚙) has a **Modeller** list. A profile is a name, a kind (`Claude` or `OpenAI
uyumlu`), a model name and, for an OpenAI-compatible server, an address, a context size, a call
limit and an optional **key variable name**. **Sakin modelleri** picks a profile per resident;
`genel` (the default) is the plain settings above. Each resident's calls go to its own profile,
so one town can mix Claude, a local model and a remote provider. The card of a resident shows its
profile as a small label, `/status` lists the profiles and who uses them, and every line of
`llm_calls.jsonl` names the profile. The spend limit applies to Claude profiles only. Remote
profiles follow the same rules as the local one (JSON schema, one answer per call, no session);
a bad key (401/403) or a server fault (5xx) five times in a row pauses the run, a rate limit
(429) does not.

**A profile only names its key.** The name (`key_env`) must end in `_API_KEY`, `_KEY` or `_TOKEN`;
the server reads the value when it calls: first from the key store of the **/ayarlar** page
(*Anahtarlar*), then from the container's environment variable of that name (put it in `.env` and
pass it in `docker-compose.yml`; one line is there for `OPENCODE_API_KEY`). If neither has it Başlat
answers with a Turkish message.

**The key store is a local file** (`.secrets/keys.json`, mode 0600, git- and docker-ignored; set
`CLAUDEVILLE_SECRETS_FILE` to move it). A value is typed into a password field, sent same-origin, and
never comes back: the page shows only "kayıtlı" and the last 4 characters. If you share the machine,
use environment variables instead.

**OpenCode.** The **OpenCode şablonu** button fills a profile for the OpenCode gateway's OpenAI
Chat Completions endpoint (`https://opencode.ai/inference/openai/v1`, key from your OpenCode
console as `Authorization: Bearer`, key variable `OPENCODE_API_KEY`). Change the model name to
any model your OpenCode account lists; add one profile per model.

## Resident voices (ElevenLabs)

The speaker button in the top bar (off by default) makes residents audible: their speech lines and
their inner thoughts (the thought of the step, no extra model call) are read by ElevenLabs
text-to-speech. Sound plays only when the map is zoomed in (1.5x or more) and the resident is near
the middle of the view; it gets quieter with the distance and fades when you zoom out, and nothing
is requested while a resident is out of earshot. An inner thought is quieter, muffled, with a faint echo.

The browser never talks to ElevenLabs and never sends text: it asks `/api/voice/` for a line id the
server registered when the step was built. Put `ELEVENLABS_API_KEY` in `.env` or enter it on
**/ayarlar → Anahtarlar**. Limits: 20 000 characters per run (`CLAUDEVILLE_VOICE_BUDGET_CHARS` or the
/ayarlar page; when it runs out the town goes back to text and the ⚙ menu says so), 300 characters
per line, a disk cache per run (a second listen is free), two calls in flight, timeout and retries.
Voices are picked from your account's list by gender and age (`reverie/towns/cinarli.json`); pick
another per resident on /ayarlar. Model: `eleven_flash_v2_5` (`ELEVENLABS_MODEL` changes it).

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
- **Olay duyur** / **Olay iptal**: announce a town event (up to 200 characters, an optional place,
  time and kind: tehlike, kutlama or kötü haber; at most two open at once). Without a place it is
  an announcement: everyone hears it and the ones awake notice it within about ten simulated
  minutes. With a place it spreads like word of mouth: those standing there see it, the others hear
  it later, nearest first and "from" someone, and a kind gives a feeling (weaker when only heard).
  Cancelling takes it back.

- **Yalnız seçtiklerim görsün** (in the Olay tab, next to **Herkese duyur**): the experiment desk.
  Write a thing, an event or a note (3 to 200 characters) and choose who sees it: up to six residents by
  name, or everyone standing in one place at that moment. The chosen residents take it as something
  they saw with their own eyes. Nobody else knows; if they hear it from a witness it reaches them as
  hearsay. The panel tells you who will see it.

Everything you do is listed in the feed, and your wallet and open events are restored after a restart.

## Diaries

Each night, when a resident goes to bed, they write one first-person Turkish diary entry (four to seven
sentences) about their day. If the model fails, the call is repeated up to three times and then a plain
fallback line is stored; the night is not skipped while an entry is owed. The next day the resident
remembers yesterday's entry. Entries live in `<run>/personas/<name>/bootstrap_memory/diary.json`,
the panel's **Günlük** section shows them, and `/api/diary/?name=<resident>&limit=<n>` returns them
(newest first, `limit` optional, `404` for an unknown name).

## Memory, hearsay and doubt

These parts make a resident act less like a script. None of them adds a model call, apart from the
one repeat when an answer breaks character (see "Staying a person"): each one is either plain code or
an extra field in a call the resident already makes.

- **Recall.** What comes to a resident's mind depends on how recent a memory is, how much it mattered
  and whether it is about the people in front of them. A week-old memory still counts for about half.
- **Who said it.** A thing a resident heard is stored with its teller and a belief between 0 and 1.
  The belief starts from the trust the resident has in the teller, is lower when the teller only
  passed it on, and rises when a second, independent person says the same. The code never decides
  whether a claim is true. It labels the source and the belief; the model, playing the resident,
  decides how to react.
- **The visitor's word.** What you say in Konuş is hearsay too. Repeating it raises the belief a
  little each time, but never past 0.9 on your word alone.
- **Night weighing.** The diary call also carries up to three things the resident heard and is not
  sure of. The resident weighs each against the day they lived (`doğru`, `yanlış` or `bilemiyorum`,
  with a short reason) and may note up to two things the day taught them. The belief moves with the
  verdict. These marked lines are stripped from the diary entry.
- **Staying a person.** If a spoken line or a diary entry presents the resident as a model or an
  assistant ("as an AI...", an assistant's refusal or offer of help), the answer is asked for once
  more; if it breaks again the resident says nothing that step. The topic is not forbidden: a resident may say "Ben mi yapay zekayım? Kırk yıldır
  bu fırındayım." You can try to talk a resident into believing they are a machine. That goes
  through belief like any other claim.
- **A voice each.** Every Çınarlı resident has a voice card: a few sample lines in their own way of talking.
  `python reverie/robotik_olc.py <run>` reads a finished run's talks and prints how many lines sound
  like a service assistant, echo the other speaker or repeat word for word.
- **The day.** Season, weather and fixed-date public holidays come from the date alone, so the same
  date gives the same day after a restart. Weather stays for two to four days.

Known limits: a first name that is also a common word (Ramazan, Kadir) can be taken for a person in
a heard sentence. How well a small local model keeps the night format has not been measured yet.

## Illness

Residents catch the odd cold, an upset stomach, a headache, a sore back (the old ones a flare-up of
their aches). Code decides it, not the model: once a day each healthy resident draws against a risk
that grows with winter, bad weather, age, exhaustion and hours spent in a room with someone who has a
cold; the same run, resident and date always give the same draw. About one illness a week in a
six-resident winter town, never serious, no death, no epidemic. A sick resident goes through
*belirti, hasta, nekahet* (symptoms, ill, recovering) in whole days, tires faster, and on a
home-bound ill day the day plan is told as a fact that work is out; the model still decides how to
spend the day (a pharmacy is named only if the town's map has one). Whoever has the sick one in
sight sees it first-hand ("Kendi gözünle gördün"); everyone else hears it as ordinary hearsay, and
the one who sees is told the sick one's place is left without its owner. A visitor saying "X is ill"
plants a belief only, it never makes X ill. The state is saved with the run; the resident card
shows a small mark. No extra model calls (`persona/health.py`, `tests/test_health.py`).

## Long-term goals

Every Çınarlı resident has one or two goals that stretch over weeks (grow the shop, save for an exam
fee, learn a trade, patch things up with someone). They are listed per resident in
`reverie/towns/cinarli.json` (`goals`); the first is active, the next takes over when it is reached or
given up. A goal is a short Turkish sentence plus a measurable condition: the money in the purse,
conversations begun with a named person, or hours spent at a named place. Code measures the progress
from state, never from words, and keeps it in the run folder, so it survives save and load. A smaller
set (6 residents) keeps only goals about people who are in it; the old Smallville sets have none and
behave as before.

A goal adds no model call. One short line joins calls the resident already makes: the day plan and
the night's diary always get it; a step gets it only when it matters (the person it is about is
there, the resident is at the place, or money just moved), and then at most once every 12 simulated
hours, so residents do not mention their goal in every conversation. The night line says if the day
brought them closer, and the diary may carry hope or discouragement. A goal with no gain for 7 days is
put to the resident at night ("still want it?"); after 14 days without gain it is given up and the
next one takes over. The resident's card shows the active goal and its progress on one line.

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
`make sahte` runs a live town on a scripted fake model inside the container (`reverie/dev_fake_llm.py`, no Claude or network) at http://127.0.0.1:8790/simulator_home (stop with `docker rm -f <project>-sahte`).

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
lokanta, kıraathane, okul, yurt; meslekler, vardiyalar ve tezgâhlar; dükkânlar sahibinin vardiyasında ve
yerindeyken açıktır (sahibi hastaysa kapalı), resmî tatilde okul kapanır ama esnaf açık kalır, yağmurda ve karda gezinti önerilmez), "Kasabaya gir" paneli (konuş, para
ver, sipariş ver, olay duyur ya da iptal et; her koşuda 1000 TL cüzdan), her gece her sakinin yazdığı
günlük (panelde "Günlük" bölümü, `/api/diary/`) ve Claude yerine yerel model (`make yerel`, `make llm-olc`,
`.env` içinde `CLAUDEVILLE_LLM_PROVIDER=openai`). Sakinler duyduklarını kimden duyduklarıyla birlikte
hatırlar ve anlatana güvendikleri kadar inanır; gece günlük yazarken emin olmadıkları söylentileri
o gün yaşadıklarına göre tartar. Ziyaretçinin sözü de söylentidir: tekrar etmek inancı biraz artırır
ama tek başına tam inandırmaz. Olay sekmesindeki **Yalnız seçtiklerim görsün** ile bir şeyi yalnız
seçtiğin sakinlere (ya da bir mekândakilere) gösterebilirsin; onlar kendi gözleriyle görmüş sayılır,
diğerleri ancak onlardan duyar. Yeri olan bir olayı oradakiler görür, diğerleri uzaklığa göre gecikmeyle ve "X'ten duydun" diye öğrenir; olay türü (tehlike, kutlama, kötü haber) bir duygu verir. Konuşmada her söz bir tavırla (kabul, ertele, hayır, şaka, soğuk) gelir; kırgın olunan kişiye sıcak kabul seyrektir ve cevap sakinin ses kartından çok uzunsa bir kez kısaltması istenir (`reverie/robotik_olc.py` bunları sayar). Gün akışı tohumludur: akşam ve öğle yeri, plansız boşluk ve pazar ayrı akar. Sakin kendini model ya da asistan olarak sunarsa o cevap reddedilir;
"yapay zeka" konusunu konuşmak serbesttir. Sakinler ara sıra hafifçe hastalanır (üşütme, mide, baş ya da bel ağrısı); hastalığı kod başlatır ve ilerletir, gören kendi gözüyle görmüş sayılır, diğerleri söylenti olarak duyar. Her sakinin haftalara yayılan 1-2 hedefi vardır (para biriktirmek, bir kişiyle görüşmek, bir yerde
vakit geçirmek; `reverie/towns/cinarli.json`); ilerlemeyi kod ölçer, hedef yalnız ilgili olduğunda
bağlama girer ve kartta tek satırda görünür. Bozuk cevapta tek bir tekrar dışında bunların hiçbiri ek model çağrısı yapmaz. Yerel model kapalıysa Başlat reddedilir; koşu
ortasında kapanırsa simülasyon duraklar, model dönünce kaldığı yerden sürer. Konteyner yeniden
başlayınca kasaba kaldığı yerden devam eder; sıfırdan başlamak için Başlat'tan önce **Yeni kasaba**'yı
işaretle. Gerçek modeli denemek için yukarıdaki "Trying a real model" adımlarını izle: önce 6 sakinle
çıtasız ısınma, sonra 16 sakinle ölçülü koşu.

Model ayarları (sağlayıcı, Claude modeli, yerel sunucu adresi ve model adı, bağlam, eşzamanlı çağrı) sayfadaki
⚙ menüsünden de yapılır; `.env` değerleri varsayılandır, seçim tarayıcıda saklanır.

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
