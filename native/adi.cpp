// Douglas ADI on the existing Heston grid. Python owns grid and boundary policy.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include "doubles.hpp"
#include <cmath>
#include <vector>

namespace {
using Grid = std::vector<double>;
using Index = Py_ssize_t;

// One system per column. Boundary coupling stays in the first lower and
// last upper rows. Interior upper entries become Thomas c-primes.
struct Factors {
    Index rows, cols;
    Grid lower, pivot, upper;

    Factors(Index n, Index m) : rows(n), cols(m), lower(n*m), pivot(n*m), upper(n*m) {}

    void set(Index k, double diffusion, double drift, double rate, double h) {
        lower[k] = -h*(diffusion-drift);
        pivot[k] = 1.0-h*(-2.0*diffusion-rate);
        upper[k] = -h*(diffusion+drift);
    }

    bool factor() {
        for (Index k = 0; k < rows*cols; ++k) {
            if (k >= cols) pivot[k] -= lower[k]*upper[k-cols];
            if (pivot[k] == 0.0 || !std::isfinite(pivot[k])) return false;
            if (k < (rows-1)*cols) upper[k] /= pivot[k];
        }
        return true;
    }

    // y includes a boundary row at each end, excluded from the solve.
    void solve(Grid& y) const {
        double* rhs = y.data()+cols;
        const Index last = (rows-1)*cols;
        for (Index j = 0; j < cols; ++j) {
            rhs[j] = (rhs[j]-lower[j]*y[j])/pivot[j];
            rhs[last+j] -= upper[last+j]*rhs[last+cols+j];
        }
        for (Index i = 1; i < rows; ++i) {
            for (Index j = 0; j < cols; ++j) {
                const Index k = i*cols+j;
                rhs[k] = (rhs[k]-lower[k]*rhs[k-cols])/pivot[k];
            }
        }
        for (Index i = rows-2; i >= 0; --i) {
            for (Index j = 0; j < cols; ++j) {
                const Index k = i*cols+j;
                rhs[k] -= upper[k]*rhs[k+cols];
            }
        }
    }
};

PyObject* advance(PyObject*, PyObject* args) {
    PyObject *spots, *variances, *values, *boundaries;
    double dt, h, rate, kappa, theta, xi, rho;
    if (!PyArg_ParseTuple(args, "OOOOddddddd", &spots, &variances, &values, &boundaries,
                          &dt, &h, &rate, &kappa, &theta, &xi, &rho)) return nullptr;
    Doubles sg, vg, initial, edges;
    if (!sg.load(spots, 1) || !vg.load(variances, 1) ||
        !initial.load(values, 2) || !edges.load(boundaries, 2)) return nullptr;
    const Index n = sg.view.shape[0], m = vg.view.shape[0], steps = edges.view.shape[0];
    if (n < 5 || m < 5 || n > 1000000/m || steps < 1 || steps > 100000 ||
        initial.view.shape[0] != n || initial.view.shape[1] != m || edges.view.shape[1] != 2) {
        PyErr_SetString(PyExc_ValueError, "incompatible Heston ADI grid or boundaries");
        return nullptr;
    }
    const double *s = sg.data(), *v = vg.data();
    const double ds = s[1]-s[0], dv = v[1]-v[0];
    if (!(ds > 0 && dv > 0)) Py_RETURN_NONE;
    try {
        Factors spot(n-2, m), variance(m-2, n);
        for (Index i = 1; i < n-1; ++i) {
            for (Index j = 0; j < m; ++j) {
                spot.set((i-1)*m+j, 0.5*v[j]*s[i]*s[i]/(ds*ds),
                         0.5*rate*s[i]/ds, rate, h);
            }
        }
        for (Index j = 1; j < m-1; ++j) {
            for (Index i = 0; i < n; ++i) {
                variance.set((j-1)*n+i, 0.5*xi*xi*v[j]/(dv*dv),
                             0.5*kappa*(theta-v[j])/dv, 0.0, h);
            }
        }
        if (!spot.factor() || !variance.factor()) Py_RETURN_NONE;
        Grid y(initial.data(), initial.data()+n*m), z(n*m), var_op(n*m), transposed(n*m);
        for (Index t = 0; t < steps; ++t) {
            const double low = edges.data()[2*t], high = edges.data()[2*t+1];
            // The two spot boundary rows are fixed independently of variance.
            // The variance solve does not couple them to any interior spot.
            for (Index j = 0; j < m; ++j) {
                z[j] = low;
                z[(n-1)*m+j] = high;
            }
            for (Index i = 1; i < n-1; ++i) {
                for (Index j = 0; j < m; ++j) {
                    const Index k = i*m+j;
                    const double ss = (y[k-m]-2.0*y[k]+y[k+m])/(ds*ds);
                    const double sx = (y[k+m]-y[k-m])/(2.0*ds);
                    const double a = 0.5*v[j]*s[i]*s[i]*ss + rate*s[i]*sx - rate*y[k];
                    double mixed = 0.0;
                    if (j > 0 && j < m-1) {
                        const double vv = (y[k-1]-2.0*y[k]+y[k+1])/(dv*dv);
                        const double vx = (y[k+1]-y[k-1])/(2.0*dv);
                        var_op[k] = 0.5*xi*xi*v[j]*vv + kappa*(theta-v[j])*vx;
                        const double cross = (y[k+m+1]-y[k+m-1]-y[k-m+1]+y[k-m-1])/(4.0*ds*dv);
                        mixed = rho*xi*v[j]*s[i]*cross;
                    }
                    z[k] = y[k]+dt*(a+var_op[k]+mixed)-h*a;
                }
            }
            spot.solve(z);
            for (Index i = 0; i < n; ++i)
                for (Index j = 0; j < m; ++j)
                    transposed[j*n+i] = z[i*m+j]-h*var_op[i*m+j];
            variance.solve(transposed);
            for (Index i = 1; i < n-1; ++i) {
                for (Index j = 1; j < m-1; ++j) y[i*m+j] = transposed[j*n+i];
                y[i*m] = y[i*m+1];
                y[i*m+m-1] = y[i*m+m-2];
            }
            for (Index j = 0; j < m; ++j) {
                y[j] = low;
                y[(n-1)*m+j] = high;
            }
        }
        for (double value : y) if (!std::isfinite(value)) Py_RETURN_NONE;
        return PyBytes_FromStringAndSize(reinterpret_cast<const char*>(y.data()), initial.view.len);
    } catch (const std::bad_alloc&) {
        return PyErr_NoMemory();
    }
}

PyMethodDef methods[] = {{"advance", advance, METH_VARARGS, nullptr}, {nullptr, nullptr, 0, nullptr}};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_adi", nullptr, -1, methods};
}
PyMODINIT_FUNC PyInit__adi() { return PyModule_Create(&module); }
