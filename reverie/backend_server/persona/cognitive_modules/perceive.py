"""
Original Author: Joon Sung Park (joonspk@stanford.edu)
Heavily modified for Claudeville (Claude CLI port)

File: perceive.py
Description: This defines the "Perceive" module for generative agents.

Claudeville: Poignancy scoring simplified - the unified prompt system handles
importance via model judgment in the thoughts response.
"""

import datetime
import math
import re
from operator import itemgetter

from persona.turkce import fold, is_idle


# Poignancy (1-10) from the situation, no model call (WP22). Formula:
#   event = BASE_EVENT(2) | IDLE(1) | + PERSON(2) if the subject is another resident
#           + KNOWN(1) if limbic holds a relationship with them
#           + TOWARD_ME(2) if I am the object  + MONEY(2) if my ledger booked a payment now
#           + VISITOR(3) if the subject is the visitor (a waiting inbox lifts nothing else)
#           + TOWN(1) if the description shares a long word with a town news line
#           + MOOD(0-2): my mood label's distance from neutral // 2
#   chat  = BASE_CHAT(4) + EXCHANGE(1) if the other side spoke at least twice
#           + LONG(1) from 6 lines + the same PERSON/KNOWN/VISITOR/MONEY/MOOD bonuses
BASE_EVENT, IDLE, BASE_CHAT = 2, 1, 4
PERSON, KNOWN, TOWARD_ME, MONEY, VISITOR, TOWN = 2, 1, 2, 2, 3, 1
EXCHANGE, LONG_TALK = 1, 6  # LONG_TALK: lines from which a talk counts as long
MONEY_WINDOW = datetime.timedelta(minutes=5)
DARK_VISION = 2  # tiles one sees around oneself in the dark (outside.py: in_dark)
VISITOR_NAMES = ("ziyaretci", "visitor")


def _mood_bonus(persona):
    """0-2 from the mood label persona._mood_seen (read only): how far from neutral."""
    from persona.emotions import TR_MOOD
    label = (getattr(persona, "_mood_seen", None) or (None,))[0]
    ladder = list(TR_MOOD)
    return abs(ladder.index(label) - ladder.index("neutral")) // 2 if label in ladder else 0


def _is_visitor(name):
    return fold(str(name or "")).split(":")[-1].strip() in VISITOR_NAMES


def _knows(persona, name):
    """True when limbic holds a relationship with `name` (read only); False when unreadable."""
    try:
        from persona import emotions
        return name in emotions.mind(persona).state.relationships
    except Exception:
        return False


def _paid_now(persona):
    now = getattr(persona.scratch, "curr_time", None)
    return bool(now) and any(
        isinstance(t, datetime.datetime) and datetime.timedelta(0) <= now - t <= MONEY_WINDOW
        for t, _ in getattr(persona.scratch, "money_ledger", None) or [])


def _town_hit(persona, description):
    news = getattr(persona.scratch, "town_news", None)
    words = {w for w in re.findall(r"\w+", fold(description)) if len(w) >= 5}
    return any(words & {w for w in re.findall(r"\w+", fold(str(n))) if len(w) >= 5}
               for n in news if isinstance(n, str)) if isinstance(news, list) else False


def generate_poig_score(persona, event_type, description, s=None, p=None, o=None,
                        partner=None, lines=None):
    """Poignancy 1-10 for an event or a talk from what the simulation knows (formula above).

    s/p/o are the event's triple (the subject of a resident event has no ':' in it);
    partner/lines describe a talk. Missing signals only lower the score."""
    me = getattr(persona, "name", None) or getattr(persona.scratch, "name", "")
    if event_type == "chat":
        who = partner or o
        score = BASE_CHAT
        mine = [e for e in lines or [] if isinstance(e, (list, tuple)) and len(e) >= 2]
        if sum(1 for e in mine if e[0] != me) >= 2:
            score += EXCHANGE
        if len(mine) >= LONG_TALK:
            score += 1
        if _is_visitor(who):
            score += VISITOR
        elif who:
            score += PERSON - 1 + (KNOWN if _knows(persona, who) else 0)
        score += (MONEY if _paid_now(persona) else 0) + _mood_bonus(persona)
        return max(1, min(10, score))
    if is_idle(description):
        return IDLE
    score = BASE_EVENT
    subject = str(s or "")
    other = subject and ":" not in subject and subject != me
    if _is_visitor(subject):
        score += VISITOR
    elif other:
        score += PERSON + (KNOWN if _knows(persona, subject) else 0)
    if o and str(o) == me:
        score += TOWARD_ME
    if _paid_now(persona):
        score += MONEY
    if _town_hit(persona, description):
        score += TOWN
    return max(1, min(10, score + _mood_bonus(persona)))


def perceive(persona, maze):
    """
    Perceives events around the persona and saves it to the memory, both events
    and spaces.

    We first perceive the events nearby the persona, as determined by its
    <vision_r>. If there are a lot of events happening within that radius, we
    take the <att_bandwidth> of the closest events. Finally, we check whether
    any of them are new, as determined by <retention>. If they are new, then we
    save those and return the <ConceptNode> instances for those events.

    INPUT:
      persona: An instance of <Persona> that represents the current persona.
      maze: An instance of <Maze> that represents the current maze in which the
            persona is acting in.
    OUTPUT:
      ret_events: a list of <ConceptNode> that are perceived and new.
    """
    # PERCEIVE SPACE
    # We get the nearby tiles given our current tile and the persona's vision
    # radius.
    # In the dark (outside.py sets in_dark each step) one sees only DARK_VISION tiles.
    vision_r = persona.scratch.vision_r
    if getattr(persona.scratch, "in_dark", False):
        vision_r = min(vision_r, DARK_VISION)
    nearby_tiles = maze.get_nearby_tiles(persona.scratch.curr_tile, vision_r)

    # We then store the perceived space. Note that the s_mem of the persona is
    # in the form of a tree constructed using dictionaries.
    for i in nearby_tiles:
        i = maze.access_tile(i)
        if i["world"]:
            if i["world"] not in persona.s_mem.tree:
                persona.s_mem.tree[i["world"]] = {}
        if i["sector"]:
            if i["sector"] not in persona.s_mem.tree[i["world"]]:
                persona.s_mem.tree[i["world"]][i["sector"]] = {}
        if i["arena"]:
            if i["arena"] not in persona.s_mem.tree[i["world"]][i["sector"]]:
                persona.s_mem.tree[i["world"]][i["sector"]][i["arena"]] = []
        if i["game_object"]:
            if (
                i["game_object"]
                not in persona.s_mem.tree[i["world"]][i["sector"]][i["arena"]]
            ):
                persona.s_mem.tree[i["world"]][i["sector"]][i["arena"]] += [
                    i["game_object"]
                ]

    # PERCEIVE EVENTS.
    # We will perceive events that take place in the same arena as the
    # persona's current arena.
    curr_arena_path = maze.get_tile_path(persona.scratch.curr_tile, "arena")
    # We do not perceive the same event twice (this can happen if an object is
    # extended across multiple tiles).
    percept_events_set = set()
    # We will order our percept based on the distance, with the closest ones
    # getting priorities.
    percept_events_list = []
    # First, we put all events that are occuring in the nearby tiles into the
    # percept_events_list
    for tile in nearby_tiles:
        tile_details = maze.access_tile(tile)
        if tile_details["events"]:
            if maze.get_tile_path(tile, "arena") == curr_arena_path:
                # This calculates the distance between the persona's current tile,
                # and the target tile.
                dist = math.dist(
                    [tile[0], tile[1]],
                    [persona.scratch.curr_tile[0], persona.scratch.curr_tile[1]],
                )
                # Add any relevant events to our temp set/list with the distant info.
                for event in tile_details["events"]:
                    if event not in percept_events_set:
                        percept_events_list += [[dist, event]]
                        percept_events_set.add(event)

    # We sort, and perceive only persona.scratch.att_bandwidth of the closest
    # events. If the bandwidth is larger, then it means the persona can perceive
    # more elements within a small area.
    percept_events_list = sorted(percept_events_list, key=itemgetter(0))
    perceived_events = []
    for dist, event in percept_events_list[: persona.scratch.att_bandwidth]:
        perceived_events += [event]

    # Storing events.
    # <ret_events> is a list of <ConceptNode> instances from the persona's
    # associative memory.
    ret_events = []
    for p_event in perceived_events:
        s, p, o, desc = p_event
        if not p:
            # If the object is not present, then it's idle - skip logging these
            # as they add noise to memory without providing useful information
            continue

        desc = f"{s.split(':')[-1]} is {desc}"
        p_event = (s, p, o)

        # We retrieve the latest persona.scratch.retention events. If there is
        # something new that is happening (that is, p_event not in latest_events),
        # then we add that event to the a_mem and return it.
        latest_events = persona.a_mem.get_summarized_latest_events(
            persona.scratch.retention
        )
        if p_event not in latest_events:
            # We start by managing keywords.
            keywords = set()
            sub = p_event[0]
            obj = p_event[2]
            if ":" in p_event[0]:
                sub = p_event[0].split(":")[-1]
            if ":" in p_event[2]:
                obj = p_event[2].split(":")[-1]
            keywords.update([sub, obj])

            # NOTE: Embedding generation has been removed.
            # We still extract a description key for node identification.
            desc_embedding_in = desc
            if "(" in desc:
                desc_embedding_in = (
                    desc_embedding_in.split("(")[1].split(")")[0].strip()
                )

            # Get event poignancy.
            event_poignancy = generate_poig_score(
                persona, "event", desc_embedding_in, s=sub, p=p_event[1], o=obj)

            # If we observe the persona's self chat, we include that in the memory
            # of the persona here.
            chat_node_ids = []
            if p_event[0] == f"{persona.name}" and p_event[1] == "chat with":
                curr_event = persona.scratch.act_event
                # NOTE: Embedding generation removed - using description key only
                chat_poignancy = generate_poig_score(
                    persona, "chat", persona.scratch.act_description,
                    partner=obj, lines=persona.scratch.chat
                )
                chat_node = persona.a_mem.add_chat(
                    persona.scratch.curr_time,
                    None,
                    curr_event[0],
                    curr_event[1],
                    curr_event[2],
                    persona.scratch.act_description,
                    keywords,
                    chat_poignancy,
                    persona.scratch.act_description,
                    persona.scratch.chat,
                )
                chat_node_ids = [chat_node.node_id]

            # Finally, we add the current event to the agent's memory.
            ret_events += [
                persona.a_mem.add_event(
                    persona.scratch.curr_time,
                    None,
                    s,
                    p,
                    o,
                    desc,
                    keywords,
                    event_poignancy,
                    desc_embedding_in,
                    chat_node_ids,
                )
            ]
            persona.scratch.importance_trigger_curr -= event_poignancy
            persona.scratch.importance_ele_n += 1

    return ret_events
