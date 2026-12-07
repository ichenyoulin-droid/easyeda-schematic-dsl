"""Ordered rectangle scans. Return indices so diagnostics retain source order."""
from cpython.mem cimport PyMem_Calloc, PyMem_Free


cdef struct Rect:
    double left, bottom, right, top, radius


cdef class Rectangles:
    cdef Rect *data
    cdef Py_ssize_t count

    def __init__(self, items, *, marks=False):
        self.count = len(items)
        self.data = <Rect *>PyMem_Calloc(max(self.count, 1), sizeof(Rect))
        if self.data == NULL:
            raise MemoryError()
        cdef Py_ssize_t i
        for i in range(self.count):
            item = items[i]
            if marks:
                left, bottom, right, top = item.box
                self.data[i] = Rect(left, bottom, right, top, item.radius)
            else:
                self.data[i] = Rect(item.left, item.bottom, item.right, item.top, 0)

    def __dealloc__(self):
        PyMem_Free(self.data)

    def hits(self, Py_ssize_t row, Rectangles targets, Py_ssize_t start, bint inclusive):
        cdef Py_ssize_t j
        cdef Rect a, b
        if not 0 <= row < self.count or not 0 <= start <= targets.count:
            raise IndexError("rectangle scan outside buffer")
        a = self.data[row]
        matches = []
        for j in range(start, targets.count):
            b = targets.data[j]
            if inclusive:
                if a.left <= b.right and b.left <= a.right and a.bottom <= b.top and b.bottom <= a.top:
                    matches.append(j)
            elif a.left < b.right and b.left < a.right and a.bottom < b.top and b.bottom < a.top:
                matches.append(j)
        return matches

    def nearby(self, Py_ssize_t row, double scan_gap):
        # The caller sorted marks by left edge minus stroke radius. Screen by
        # axis separation, leaving exact Euclidean distance and exemptions intact.
        cdef Py_ssize_t j
        cdef Rect a, b
        if not 0 <= row < self.count:
            raise IndexError("clearance scan outside buffer")
        a = self.data[row]
        matches = []
        for j in range(row + 1, self.count):
            b = self.data[j]
            if b.left - b.radius - a.right - a.radius > scan_gap:
                break
            if max(0., b.bottom - a.top, a.bottom - b.top) - a.radius - b.radius <= scan_gap:
                matches.append(j)
        return matches
