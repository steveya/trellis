#pragma once
#include <Python.h>
#include <cstdint>
#include <cstring>

struct Doubles {
    Py_buffer view{};
    Doubles() = default;
    Doubles(const Doubles&) = delete;
    Doubles& operator=(const Doubles&) = delete;
    ~Doubles() { if (view.obj) PyBuffer_Release(&view); }

    bool load(PyObject* obj, int rank) {
        if (PyObject_GetBuffer(obj, &view, PyBUF_FORMAT | PyBUF_STRIDES) < 0)
            return false;
        if (view.ndim != rank || !view.format || std::strcmp(view.format, "d") ||
            view.itemsize != sizeof(double) || !PyBuffer_IsContiguous(&view, 'C') ||
            reinterpret_cast<std::uintptr_t>(view.buf) % alignof(double)) {
            PyErr_SetString(PyExc_ValueError, "expected contiguous native double array");
            return false;
        }
        return true;
    }
    const double* data() const { return static_cast<const double*>(view.buf); }
};
