// Scalar, unrestricted American puts only. Both paths use two rolling levels.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <vector>

namespace {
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

template<class Spot, class Continuation>
PyObject* rollback(Py_ssize_t n, double strike, Spot spot, Continuation continuation) {
    try {
        std::vector<double> a(n+1), b(n+1);
        auto intrinsic = [&](Py_ssize_t i, Py_ssize_t j) {
            return std::max(strike - spot(i, j), 0.0);
        };
        for (Py_ssize_t j = 0; j <= n; ++j) a[j] = intrinsic(n, j);
        for (Py_ssize_t i = n-1; i >= 0; --i) {
            for (Py_ssize_t j = 0; j <= i; ++j) {
                const double exercise = intrinsic(i, j);
                const double hold = continuation(i, j, a[j], a[j+1]);
                // numpy.maximum propagates NaN from either operand.
                b[j] = std::isnan(exercise) ? exercise : std::max(hold, exercise);
            }
            a.swap(b);
        }
        return PyFloat_FromDouble(a[0]);
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}

PyObject* compact(PyObject*, PyObject* args) {
    double k, p, df;
    PyObject *up, *down;
    if (!PyArg_ParseTuple(args, "dddOO", &k, &p, &df, &up, &down)) return nullptr;
    Doubles u, d;
    if (!u.load(up, 1) || !d.load(down, 1)) return nullptr;
    const auto width = u.view.shape[0];
    if (width < 2 || width > 100001 || d.view.shape[0] != width) {
        PyErr_SetString(PyExc_ValueError, "incompatible CRR powers");
        return nullptr;
    }
    return rollback(width-1, k,
        [=, x=u.data(), y=d.data()](auto i, auto j) { return x[j]*y[i-j]; },
        [=](auto, auto, double lo, double hi) { return df*((1.0-p)*lo+p*hi); });
}

PyObject* dense(PyObject*, PyObject* args) {
    double k;
    PyObject *states, *discounts, *probs;
    if (!PyArg_ParseTuple(args, "dOOO", &k, &states, &discounts, &probs)) return nullptr;
    Doubles s, df, p;
    if (!s.load(states, 2) || !df.load(discounts, 2) || !p.load(probs, 3)) return nullptr;
    const auto width = s.view.shape[0];
    if (width < 2 || width > 100001 || s.view.shape[1] != width ||
        df.view.shape[0] != width || df.view.shape[1] != width ||
        p.view.shape[0] != width-1 || p.view.shape[1] != width || p.view.shape[2] != 2) {
        PyErr_SetString(PyExc_ValueError, "incompatible binomial lattice arrays");
        return nullptr;
    }
    return rollback(width-1, k,
        [=, x=s.data()](auto i, auto j) { return x[i*width+j]; },
        [=, f=df.data(), q=p.data()](auto i, auto j, double lo, double hi) {
            const auto pos = i*width+j;
            return f[pos]*(q[2*pos]*lo+q[2*pos+1]*hi);
        });
}

PyMethodDef methods[] = {
    {"compact", compact, METH_VARARGS, nullptr},
    {"dense", dense, METH_VARARGS, nullptr},
    {nullptr, nullptr, 0, nullptr}
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_crr", nullptr, -1, methods};
}
PyMODINIT_FUNC PyInit__crr() { return PyModule_Create(&module); }
