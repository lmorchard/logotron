from __future__ import annotations

import textwrap

# Shared Logo stamp & botanical procedures available to any species module.
STAMPS: dict[str, str] = {
    "stamp.bead": textwrap.dedent(
        """\
        to stamp.bead :cx :cy :r :isfilled :ps :col
          setpencolor :col
          setpensize :ps
          pu setxy :cx :cy seth 0 pd
          ifelse :isfilled > 0 [
            filled :col [ arc 360 :r ]
          ] [
            arc 360 :r
          ]
        end"""
    ),
    "stamp.rosette": textwrap.dedent(
        """\
        to stamp.rosette :cx :cy :petals :sides :r :ps :col
          setpencolor :col
          setpensize :ps
          localmake "step (:r * 2.4 / :sides)
          repeat :petals [
            pu setxy :cx :cy seth (repcount * 360 / :petals) pd
            repeat :sides [
              fd :step
              rt (360 / :sides)
            ]
          ]
        end"""
    ),
    "_fern.branch": textwrap.dedent(
        """\
        to _fern.branch :d :l :ang
          if :d <= 0 [ stop ]
          fd :l
          lt :ang
          _fern.branch (:d - 1) (:l * 0.72) :ang
          rt (:ang * 2)
          _fern.branch (:d - 1) (:l * 0.68) :ang
          lt :ang
          bk :l
        end"""
    ),
    "stamp.fern": textwrap.dedent(
        """\
        to stamp.fern :cx :cy :hdg :d :l :ang :ps :col
          setpencolor :col
          setpensize :ps
          pu setxy :cx :cy seth :hdg pd
          _fern.branch :d :l :ang
        end"""
    ),
}
