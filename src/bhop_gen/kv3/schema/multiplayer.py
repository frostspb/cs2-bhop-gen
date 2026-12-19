"""Multiplayer cvars out of the box: ``logic_auto`` -> ``point_servercommand``.

Grounded on the Hammer reference ``refs/io_sample.txt`` (``dmxconvert -oe
keyvalues2`` of a hand-built map): a connection is one ``DmeConnectionData``
element of the source entity's ``connectionsData`` array, and both classes are
declared in ``game/core/base.fgd`` (not in ``csgo.fgd``).  The template
carries neither class, so both entities are cloned from the point-entity
prototype ``info_teleport_destination`` (the ``trigger_push`` precedent).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from bhop_gen.kv3 import Attr, Element, clone, new_element_id

from .constants import (
    CLASSNAME_KEY,
    ORIGIN_KEY,
    TARGETNAME_KEY,
    TELEPORT_DESTINATION_CLASSNAME,
    Vec3,
)
from .helpers import _properties, _set_vec3

if TYPE_CHECKING:
    from .document import MapDocument

LOGIC_AUTO_CLASSNAME = "logic_auto"
SERVER_COMMAND_CLASSNAME = "point_servercommand"
#: Target of every connection; the user's reference map uses the same name.
SERVER_COMMAND_TARGETNAME = "bh_srv_cmd"
#: ``logic_auto`` spawnflag 1 = "Remove on fire" (base.fgd).
LOGIC_AUTO_SPAWNFLAGS = "1"

#: The cvar chain in execution order.  ``sv_cheats 1`` must be first: the bhop
#: cvars are cheat-flagged, so they only stick once cheats are on.
BHOP_CVARS: tuple[str, ...] = (
    "sv_cheats 1",
    "sv_enablebunnyhopping 1",
    "sv_autobunnyhopping 1",
    "sv_airaccelerate 150",
    "sv_staminamax 0",
    "mp_roundtime 60",
    "mp_freezetime 0",
)
#: Seconds.  The first link fires at once, the others two ticks later, so
#: ``sv_cheats 1`` is applied before anything depends on it.
CONNECTION_FIRST_DELAY = "0"
CONNECTION_DELAY = "0.05"

CONNECTIONS_KEY = "connectionsData"
CONNECTION_TYPE = "DmeConnectionData"
#: ``targetType`` 7 of the reference link (entity by name).
CONNECTION_TARGET_TYPE = "7"
CONNECTION_TIMES_TO_FIRE = "-1"


def _connection(command: str, delay: str) -> Element:
    return Element(
        CONNECTION_TYPE,
        [
            Attr("id", "elementid", new_element_id()),
            Attr("outputName", "string", "OnMapSpawn"),
            Attr("targetType", "int", CONNECTION_TARGET_TYPE),
            Attr("targetName", "string", SERVER_COMMAND_TARGETNAME),
            Attr("inputName", "string", "Command"),
            Attr("overrideParam", "string", command),
            Attr("delay", "float", delay),
            Attr("timesToFire", "int", CONNECTION_TIMES_TO_FIRE),
        ],
    )


def _point_entity(
    prototype: Element, classname: str, origin: Vec3, properties: list[Attr]
) -> Element:
    """Clone the point-entity prototype and rebuild its class properties."""
    entity = clone(prototype)
    if entity.get("children"):
        raise ValueError(f"{TELEPORT_DESTINATION_CLASSNAME} prototype with children")
    _set_vec3(entity, ORIGIN_KEY, origin)
    props = _properties(entity)
    rebuilt: list[Attr] = [attr for attr in props.attrs if attr.key == "id"]
    rebuilt += [
        Attr(CLASSNAME_KEY, "string", classname),
        Attr("vscripts", "string", ""),
        *properties,
    ]
    props.attrs = rebuilt
    return entity


def add_multiplayer_cvars(document: MapDocument, origin: Vec3 = (0.0, 0.0, 0.0)) -> Element:
    """Attach ``point_servercommand`` + ``logic_auto`` (``OnMapSpawn`` chain).

    Returns the ``logic_auto``; the chain is ``BHOP_CVARS`` in order, one
    ``Command`` input per link.
    """
    prototype = document._prototype(TELEPORT_DESTINATION_CLASSNAME)
    command = _point_entity(
        prototype,
        SERVER_COMMAND_CLASSNAME,
        origin,
        [Attr(TARGETNAME_KEY, "string", SERVER_COMMAND_TARGETNAME)],
    )
    document._attach(command)

    auto = _point_entity(
        prototype,
        LOGIC_AUTO_CLASSNAME,
        origin,
        [
            Attr(TARGETNAME_KEY, "string", ""),
            Attr("spawnflags", "string", LOGIC_AUTO_SPAWNFLAGS),
            Attr("globalstate", "string", ""),
        ],
    )
    links = [
        _connection(cvar, CONNECTION_FIRST_DELAY if index == 0 else CONNECTION_DELAY)
        for index, cvar in enumerate(BHOP_CVARS)
    ]
    auto.set(CONNECTIONS_KEY, links, "element_array")
    return document._attach(auto)
