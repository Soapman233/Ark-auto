"""Leave enough time for a complete placement sequence and the ready prompt."""
from math import isfinite

def next_command(proposed, left, deployed, *, to_board=False, boss=False):
    if left is None:
        return proposed
    if not isfinite(left):
        raise ValueError('invalid preparation clock')
    # A reserve is not a reason to field an empty team. The framework stops
    # starting gestures in the final three seconds even when the board is empty.
    if not deployed or proposed in ('ready','g.ready'):
        return proposed
    if left <= 8:
        return 'ready'
    if to_board and proposed in ('move','g.move'):
        return proposed
    if proposed == 'end':
        return proposed
    # Moves and sales can require a second scan of the whole roster.
    reserve = 10 + min(10, deployed+2)*2.1 + (4 if boss else 0)
    if left <= reserve and deployed >= 2:
        return 'end'
    if left <= 13:
        return 'ready'
    return proposed

def fits_layout(left, moves):
    return left is None or moves == 0 or left >= 7 + 2.1*moves
