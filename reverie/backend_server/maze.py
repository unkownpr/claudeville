"""
Original Author: Joon Sung Park (joonspk@stanford.edu)
Heavily modified for Claudeville (Claude CLI port)

File: maze.py
Description: Defines the Maze class, which represents the map of the simulated
world in a 2-dimensional matrix.
"""

import json
import math
from collections import deque

from utils import collision_block_id, maze_assets_loc
from utils.file_utils import read_file_to_list

DOOR_MAX_WIDTH = 4  # tiles; wider openings are open edges, not doorways


class Maze:
    def __init__(self, maze_name):
        # READING IN THE BASIC META INFORMATION ABOUT THE MAP
        self.maze_name = maze_name
        env_matrix = f"{maze_assets_loc}/{maze_name}/matrix"
        # Reading in the meta information about the world. If you want tp see the
        # example variables, check out the maze_meta_info.json file.
        meta_info = json.load(open(f"{env_matrix}/maze_meta_info.json"))
        # <maze_width> and <maze_height> denote the number of tiles make up the
        # height and width of the map.
        self.maze_width = int(meta_info["maze_width"])
        self.maze_height = int(meta_info["maze_height"])
        # <sq_tile_size> denotes the pixel height/width of a tile.
        self.sq_tile_size = int(meta_info["sq_tile_size"])
        # <special_constraint> is a string description of any relevant special
        # constraints the world might have.
        # e.g., "planning to stay at home all day and never go out of her home"
        self.special_constraint = meta_info["special_constraint"]

        # READING IN SPECIAL BLOCKS
        # Special blocks are those that are colored in the Tiled map.

        # Here is an example row for the arena block file:
        # e.g., "25335, Double Studio, Studio, Common Room"
        # And here is another example row for the game object block file:
        # e.g, "25331, Double Studio, Studio, Bedroom 2, Painting"

        # Notice that the first element here is the color marker digit from the
        # Tiled export. Then we basically have the block path:
        # World, Sector, Arena, Game Object -- again, these paths need to be
        # unique within an instance of Reverie.
        blocks_folder = f"{env_matrix}/special_blocks"

        _wb = blocks_folder + "/world_blocks.csv"
        wb_rows = read_file_to_list(_wb, header=False)
        wb = wb_rows[0][-1]

        _sb = blocks_folder + "/sector_blocks.csv"
        sb_rows = read_file_to_list(_sb, header=False)
        sb_dict = dict()
        for i in sb_rows:
            sb_dict[i[0]] = i[-1]

        _ab = blocks_folder + "/arena_blocks.csv"
        ab_rows = read_file_to_list(_ab, header=False)
        ab_dict = dict()
        for i in ab_rows:
            ab_dict[i[0]] = i[-1]

        _gob = blocks_folder + "/game_object_blocks.csv"
        gob_rows = read_file_to_list(_gob, header=False)
        gob_dict = dict()
        for i in gob_rows:
            gob_dict[i[0]] = i[-1]

        _slb = blocks_folder + "/spawning_location_blocks.csv"
        slb_rows = read_file_to_list(_slb, header=False)
        slb_dict = dict()
        for i in slb_rows:
            slb_dict[i[0]] = i[-1]

        # [SECTION 3] Reading in the matrices
        # This is your typical two dimensional matrices. It's made up of 0s and
        # the number that represents the color block from the blocks folder.
        maze_folder = f"{env_matrix}/maze"

        _cm = maze_folder + "/collision_maze.csv"
        collision_maze_raw = read_file_to_list(_cm, header=False)[0]
        _sm = maze_folder + "/sector_maze.csv"
        sector_maze_raw = read_file_to_list(_sm, header=False)[0]
        _am = maze_folder + "/arena_maze.csv"
        arena_maze_raw = read_file_to_list(_am, header=False)[0]
        _gom = maze_folder + "/game_object_maze.csv"
        game_object_maze_raw = read_file_to_list(_gom, header=False)[0]
        _slm = maze_folder + "/spawning_location_maze.csv"
        spawning_location_maze_raw = read_file_to_list(_slm, header=False)[0]

        # Loading the maze. The mazes are taken directly from the json exports of
        # Tiled maps. They should be in csv format.
        # Importantly, they are "not" in a 2-d matrix format -- they are single
        # row matrices with the length of width x height of the maze. So we need
        # to convert here.
        # We can do this all at once since the dimension of all these matrices are
        # identical (e.g., 70 x 40).
        # example format: [['0', '0', ... '25309', '0',...], ['0',...]...]
        # 25309 is the collision bar number right now.
        self.collision_maze = []
        sector_maze = []
        arena_maze = []
        game_object_maze = []
        spawning_location_maze = []
        for i in range(0, len(collision_maze_raw), meta_info["maze_width"]):
            tw = meta_info["maze_width"]
            self.collision_maze += [collision_maze_raw[i : i + tw]]
            sector_maze += [sector_maze_raw[i : i + tw]]
            arena_maze += [arena_maze_raw[i : i + tw]]
            game_object_maze += [game_object_maze_raw[i : i + tw]]
            spawning_location_maze += [spawning_location_maze_raw[i : i + tw]]

        # Once we are done loading in the maze, we now set up self.tiles. This is
        # a matrix accessed by row:col where each access point is a dictionary
        # that contains all the things that are taking place in that tile.
        # More specifically, it contains information about its "world," "sector,"
        # "arena," "game_object," "spawning_location," as well as whether it is a
        # collision block, and a set of all events taking place in it.
        # e.g., self.tiles[32][59] = {'world': 'double studio',
        #            'sector': '', 'arena': '', 'game_object': '',
        #            'spawning_location': '', 'collision': False, 'events': set()}
        # e.g., self.tiles[9][58] = {'world': 'double studio',
        #         'sector': 'double studio', 'arena': 'bedroom 2',
        #         'game_object': 'bed', 'spawning_location': 'bedroom-2-a',
        #         'collision': False,
        #         'events': {('double studio:double studio:bedroom 2:bed',
        #                    None, None)}}
        self.tiles = []
        for i in range(self.maze_height):
            row = []
            for j in range(self.maze_width):
                tile_details = dict()
                tile_details["world"] = wb

                tile_details["sector"] = ""
                if sector_maze[i][j] in sb_dict:
                    tile_details["sector"] = sb_dict[sector_maze[i][j]]

                tile_details["arena"] = ""
                if arena_maze[i][j] in ab_dict:
                    tile_details["arena"] = ab_dict[arena_maze[i][j]]

                tile_details["game_object"] = ""
                if game_object_maze[i][j] in gob_dict:
                    tile_details["game_object"] = gob_dict[game_object_maze[i][j]]

                tile_details["spawning_location"] = ""
                if spawning_location_maze[i][j] in slb_dict:
                    tile_details["spawning_location"] = slb_dict[
                        spawning_location_maze[i][j]
                    ]

                tile_details["collision"] = False
                if self.collision_maze[i][j] != "0":
                    tile_details["collision"] = True

                tile_details["events"] = set()

                row += [tile_details]
            self.tiles += [row]
        self.doorways = self._claim_doorways()
        # Each game object occupies an event in the tile. We are setting up the
        # default event value here.
        for i in range(self.maze_height):
            for j in range(self.maze_width):
                if self.tiles[i][j]["game_object"]:
                    object_name = ":".join(
                        [
                            self.tiles[i][j]["world"],
                            self.tiles[i][j]["sector"],
                            self.tiles[i][j]["arena"],
                            self.tiles[i][j]["game_object"],
                        ]
                    )
                    go_event = (object_name, None, None, None)
                    self.tiles[i][j]["events"].add(go_event)

        # Reverse tile access.
        # <self.address_tiles> -- given a string address, we return a set of all
        # tile coordinates belonging to that address (this is opposite of
        # self.tiles that give you the string address given a coordinate). This is
        # an optimization component for finding paths for the personas' movement.
        # self.address_tiles['<spawn_loc>bedroom-2-a'] == {(58, 9)}
        # self.address_tiles['double studio:recreation:pool table']
        #   == {(29, 14), (31, 11), (30, 14), (32, 11), ...},
        self.address_tiles = dict()
        for i in range(self.maze_height):
            for j in range(self.maze_width):
                addresses = []
                if self.tiles[i][j]["sector"]:
                    add = f"{self.tiles[i][j]['world']}:"
                    add += f"{self.tiles[i][j]['sector']}"
                    addresses += [add]
                if self.tiles[i][j]["arena"]:
                    add = f"{self.tiles[i][j]['world']}:"
                    add += f"{self.tiles[i][j]['sector']}:"
                    add += f"{self.tiles[i][j]['arena']}"
                    addresses += [add]
                if self.tiles[i][j]["game_object"]:
                    add = f"{self.tiles[i][j]['world']}:"
                    add += f"{self.tiles[i][j]['sector']}:"
                    add += f"{self.tiles[i][j]['arena']}:"
                    add += f"{self.tiles[i][j]['game_object']}"
                    addresses += [add]
                if self.tiles[i][j]["spawning_location"]:
                    add = f"<spawn_loc>{self.tiles[i][j]['spawning_location']}"
                    addresses += [add]

                for add in addresses:
                    if add in self.address_tiles:
                        self.address_tiles[add].add((j, i))
                    else:
                        self.address_tiles[add] = set([(j, i)])

    def _claim_doorways(self):
        """Give each doorway threshold the room it opens into; returns those tiles.

        The map leaves the gap in a room's wall untagged (no sector, or no
        arena). Someone standing in Hobbs Cafe's doorway was then "in no
        room": the counter became a wall between them and the owner, who
        kept saying the cafe was empty with two customers in it. A threshold
        is a walkable untagged tile that touches exactly one room and sits in
        a gap at most DOOR_MAX_WIDTH wide with walls on both sides, so the
        street along a garden or an open facade is not claimed.
        """

        def walkable(x, y):
            return (0 <= x < self.maze_width and 0 <= y < self.maze_height
                    and not self.tiles[y][x]["collision"])

        def bare(x, y):
            return walkable(x, y) and not self.tiles[y][x]["arena"]

        def gap_width(x, y, px, py):
            """Untagged walkable tiles across the opening, or None if it is open."""
            width = 1
            for sign in (1, -1):
                a, b = x + sign * px, y + sign * py
                while bare(a, b):
                    width, a, b = width + 1, a + sign * px, b + sign * py
                if walkable(a, b):
                    return None  # the opening runs into a room: not a gap in a wall
            return width

        claimed = {}
        for y in range(self.maze_height):
            for x in range(self.maze_width):
                if not bare(x, y):
                    continue
                rooms = {}
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    if walkable(x + dx, y + dy) and self.tiles[y + dy][x + dx]["arena"]:
                        n = self.tiles[y + dy][x + dx]
                        rooms.setdefault((n["sector"], n["arena"]), []).append((dx, dy))
                if len(rooms) != 1:
                    continue
                (room, sides), = rooms.items()
                widths = [gap_width(x, y, dy, dx) for dx, dy in sides]  # across the opening
                if any(w is not None and w <= DOOR_MAX_WIDTH for w in widths):
                    claimed[(x, y)] = room
        for (x, y), (sector, arena) in claimed.items():
            self.tiles[y][x]["sector"], self.tiles[y][x]["arena"] = sector, arena
        return set(claimed)

    def turn_coordinate_to_tile(self, px_coordinate):
        """
        Turns a pixel coordinate to a tile coordinate.

        INPUT
          px_coordinate: The pixel coordinate of our interest. Comes in the x, y
                         format.
        OUTPUT
          tile coordinate (x, y): The tile coordinate that corresponds to the
                                  pixel coordinate.
        EXAMPLE OUTPUT
          Given (1600, 384), outputs (50, 12)
        """
        x = math.ceil(px_coordinate[0] / self.sq_tile_size)
        y = math.ceil(px_coordinate[1] / self.sq_tile_size)
        return (x, y)

    def access_tile(self, tile):
        """
        Returns the tiles details dictionary that is stored in self.tiles of the
        designated x, y location.

        INPUT
          tile: The tile coordinate of our interest in (x, y) form.
        OUTPUT
          The tile detail dictionary for the designated tile.
        EXAMPLE OUTPUT
          Given (58, 9),
          self.tiles[9][58] = {'world': 'double studio',
                'sector': 'double studio', 'arena': 'bedroom 2',
                'game_object': 'bed', 'spawning_location': 'bedroom-2-a',
                'collision': False,
                'events': {('double studio:double studio:bedroom 2:bed',
                           None, None)}}
        """
        x = tile[0]
        y = tile[1]
        return self.tiles[y][x]

    def get_tile_path(self, tile, level):
        """
        Get the tile string address given its coordinate. You designate the level
        by giving it a string level description.

        INPUT:
          tile: The tile coordinate of our interest in (x, y) form.
          level: world, sector, arena, or game object
        OUTPUT
          The string address for the tile.
        EXAMPLE OUTPUT
          Given tile=(58, 9), and level=arena,
          "double studio:double studio:bedroom 2"
        """
        x = tile[0]
        y = tile[1]
        tile = self.tiles[y][x]

        path = f"{tile['world']}"
        if level == "world":
            return path
        else:
            path += f":{tile['sector']}"

        if level == "sector":
            return path
        else:
            path += f":{tile['arena']}"

        if level == "arena":
            return path
        else:
            path += f":{tile['game_object']}"

        return path

    def get_nearby_tiles(self, tile, vision_r):
        """
        Given the current tile and vision_r, return a list of tiles that are
        within the radius. Note that this implementation looks at a square
        boundary when determining what is within the radius.
        i.e., for vision_r, returns x's.
        x x x x x
        x x x x x
        x x P x x
        x x x x x
        x x x x x

        INPUT:
          tile: The tile coordinate of our interest in (x, y) form.
          vision_r: The radius of the persona's vision.
        OUTPUT:
          nearby_tiles: a list of tiles that are within the radius.
        """
        left_end = 0
        if tile[0] - vision_r > left_end:
            left_end = tile[0] - vision_r

        right_end = self.maze_width - 1
        if tile[0] + vision_r + 1 < right_end:
            right_end = tile[0] + vision_r + 1

        bottom_end = self.maze_height - 1
        if tile[1] + vision_r + 1 < bottom_end:
            bottom_end = tile[1] + vision_r + 1

        top_end = 0
        if tile[1] - vision_r > top_end:
            top_end = tile[1] - vision_r

        nearby_tiles = []
        for i in range(left_end, right_end):
            for j in range(top_end, bottom_end):
                nearby_tiles += [(i, j)]
        return nearby_tiles

    def _is_wall(self, x, y, room=None):
        """
        Check if a tile is a wall (blocks line of sight).

        A collision tile tagged with an arena is furniture (counter, table)
        only for viewers who both stand in that same room. For anyone else it
        is a wall: on this map apartment walls, even several tiles thick,
        carry the room's arena. A collision tile with no arena is always a
        wall.

        INPUT:
          x, y: Tile coordinates
          room: (sector, arena) shared by both viewers, or None
        OUTPUT:
          True if tile is an opaque wall, False otherwise
        """
        if not (0 <= y < self.maze_height and 0 <= x < self.maze_width):
            return True  # Out of bounds = wall

        tile = self.tiles[y][x]
        if not tile.get("collision"):
            return False  # Not a collision tile at all
        if room and tile.get("arena") and (tile.get("sector"), tile["arena"]) == room:
            return False  # Furniture inside the viewers' own room
        return True

    def has_line_of_sight(self, tile1, tile2):
        """
        Check if there's a clear line of sight between two tiles (no walls).

        Uses Bresenham's line algorithm to trace tiles between the two points.
        Furniture blocks sight only between different rooms (see _is_wall).
        A diagonal step between two walls (a sealed corner) blocks too. The
        line is always traced from the smaller tile so the result is
        order-independent.

        INPUT:
          tile1: First tile coordinate (x, y)
          tile2: Second tile coordinate (x, y)
        OUTPUT:
          True if there's a clear line of sight, False if blocked by walls
        """
        x1, y1 = min(tuple(tile1), tuple(tile2))
        x2, y2 = max(tuple(tile1), tuple(tile2))

        dx = abs(x2 - x1)
        dy = abs(y2 - y1)
        sx = 1 if x1 < x2 else -1
        sy = 1 if y1 < y2 else -1
        err = dx - dy

        if self._is_wall(x1, y1) or self._is_wall(x2, y2):
            return False
        a, b = self.tiles[y1][x1], self.tiles[y2][x2]
        room = (a.get("sector"), a.get("arena"))
        if not a.get("arena") or room != (b.get("sector"), b.get("arena")):
            room = None

        x, y = x1, y1
        while True:
            # Check if current tile is a wall (not furniture)
            if self._is_wall(x, y, room):
                return False

            # Reached destination
            if x == x2 and y == y2:
                break

            e2 = 2 * err
            step_x, step_y = e2 > -dy, e2 < dx
            if (
                step_x
                and step_y
                and self._is_wall(x + sx, y, room)
                and self._is_wall(x, y + sy, room)
            ):
                return False  # Squeezing through a sealed wall corner
            if step_x:
                err -= dy
                x += sx
            if step_y:
                err += dx
                y += sy

        return True

    def add_event_from_tile(self, curr_event, tile):
        """
        Add an event triple to a tile.

        INPUT:
          curr_event: Current event triple.
            e.g., ('double studio:double studio:bedroom 2:bed', None,
                    None)
          tile: The tile coordinate of our interest in (x, y) form.
        OUPUT:
          None
        """
        self.tiles[tile[1]][tile[0]]["events"].add(curr_event)

    def remove_event_from_tile(self, curr_event, tile):
        """
        Remove an event triple from a tile.

        INPUT:
          curr_event: Current event triple.
            e.g., ('double studio:double studio:bedroom 2:bed', None,
                    None)
          tile: The tile coordinate of our interest in (x, y) form.
        OUPUT:
          None
        """
        curr_tile_ev_cp = self.tiles[tile[1]][tile[0]]["events"].copy()
        for event in curr_tile_ev_cp:
            if event == curr_event:
                self.tiles[tile[1]][tile[0]]["events"].remove(event)

    def turn_event_from_tile_idle(self, curr_event, tile):
        curr_tile_ev_cp = self.tiles[tile[1]][tile[0]]["events"].copy()
        for event in curr_tile_ev_cp:
            if event == curr_event:
                self.tiles[tile[1]][tile[0]]["events"].remove(event)
                new_event = (event[0], None, None, None)
                self.tiles[tile[1]][tile[0]]["events"].add(new_event)

    def remove_subject_events_from_tile(self, subject, tile):
        """
        Remove an event triple that has the input subject from a tile.

        INPUT:
          subject: "Isabella Rodriguez"
          tile: The tile coordinate of our interest in (x, y) form.
        OUPUT:
          None
        """
        curr_tile_ev_cp = self.tiles[tile[1]][tile[0]]["events"].copy()
        for event in curr_tile_ev_cp:
            if event[0] == subject:
                self.tiles[tile[1]][tile[0]]["events"].remove(event)

    # -- the owner's walls (outside.py) ------------------------------------
    def walkable(self, tile):
        """In the map and no collision (PathFinder's own test)."""
        x, y = tile
        return 0 <= x < self.maze_width and 0 <= y < self.maze_height \
            and self.collision_maze[y][x] != collision_block_id

    def set_block(self, tile, on):
        """The owner's wall on a tile (on) or its removal; the tile's own value comes back.
        It is a collision tile like any other: every PathFinder walks round it."""
        x, y = tile
        self.__dict__.pop("_region", None)
        blocks = self.__dict__.setdefault("owner_blocks", {})
        if on and tile not in blocks:
            blocks[tile] = self.collision_maze[y][x]
            self.collision_maze[y][x] = collision_block_id
            self.tiles[y][x]["collision"] = True
        elif not on and tile in blocks:
            self.collision_maze[y][x] = blocks.pop(tile)
            self.tiles[y][x]["collision"] = self.collision_maze[y][x] != "0"

    def clear_blocks(self):
        for tile in list(self.__dict__.get("owner_blocks", {})):
            self.set_block(tile, False)
        for tile in list(self.__dict__.get("owner_breaks", {})):
            self.set_break(tile, False)

    def set_break(self, tile, on):
        """The owner knocks the map's own wall on a tile down (on: walkable, sight goes through)
        or puts it back with the tile's own value."""
        x, y = tile
        self.__dict__.pop("_region", None)
        breaks = self.__dict__.setdefault("owner_breaks", {})
        if on and tile not in breaks:
            breaks[tile] = self.collision_maze[y][x]
            self.collision_maze[y][x] = "0"
            self.tiles[y][x]["collision"] = False
        elif not on and tile in breaks:
            self.collision_maze[y][x] = breaks.pop(tile)
            self.tiles[y][x]["collision"] = self.collision_maze[y][x] != "0"

    def cuts_off(self, tile):
        """Walling this tile would cut walkable tiles off from each other: its walkable
        neighbours no longer reach one another (4-neighbour, as PathFinder walks)."""
        x, y = tile
        near = [(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                if self.walkable((x + dx, y + dy))]
        if len(near) < 2:
            return False
        left, seen, queue = set(near[1:]), {tile, near[0]}, deque([near[0]])
        while queue and left:
            cx, cy = queue.popleft()
            for step in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if step not in seen and self.walkable(step):
                    seen.add(step)
                    left.discard(step)
                    queue.append(step)
        return bool(left)

    def region(self, seeds):
        """The walkable tiles joined to most of the seeds (4-neighbour, as PathFinder walks):
        a seed cut off from the rest does not pull its part in. cinarli's map leaves two tiles
        of Yusuf's room open to the 7507-tile strip round the map; joined in, the strip became
        "town" and the owner's body came in at (0, 0) with no way into town (2026-12-09).
        Kept until a wall goes up or comes down (set_block, set_break)."""
        seeds = frozenset(tuple(t) for t in seeds if self.walkable(tuple(t)))
        cached = self.__dict__.get("_region")
        if cached and cached[0] == seeds:
            return cached[1]
        best, left = (), set(seeds)
        while left:
            start = left.pop()
            seen, queue = {start}, deque([start])
            while queue:
                x, y = queue.popleft()
                for step in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if step not in seen and self.walkable(step):
                        seen.add(step)
                        queue.append(step)
            left -= seen
            if (len(seeds & seen), len(seen)) > (len(seeds & set(best)), len(best)):
                best = seen
        self._region = (seeds, frozenset(best))
        return self._region[1]

    def place_address(self, tile):
        """The address of where one standing on the tile is: world:sector[:arena], or
        world:sokak off every building (the bare "Çınarlı::" read as no place at all)."""
        t = self.access_tile(tuple(tile)) or {}
        if not t.get("sector"):
            return f"{t.get('world', '')}:sokak"
        return ":".join(p for p in (t.get("world", ""), t["sector"], t.get("arena", "")) if p)
