"""Independent STEP geometry for the C.1 drawing tests."""

from itertools import product

import cadquery as cq


def plate(scale=1):
    length, width, thickness = (100*scale, 60*scale, 8*scale)
    origin = (-length/2, -width/2, -thickness/2)
    blank = cq.Solid.makeBox(length, width, thickness, origin)
    cutters = [cq.Solid.makeCylinder(3.25*scale, thickness+2,
                                   (x*scale, y*scale, origin[2]-1))
               for x, y in product((-40,40), (-20,20))]
    return blank.cut(*cutters)


def asymmetric():
    base = cq.Solid.makeBox(36, 26, 8, (-18,-13,-4))
    return base.fuse(cq.Solid.makeBox(8, 10, 11, (7,-10,4)))
