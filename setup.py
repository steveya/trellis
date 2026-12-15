import os
import sys

import setuptools

mode = os.environ.get("TRELLIS_BUILD_NATIVE", "auto")
if mode not in {"auto", "0", "1"}:
    raise ValueError("TRELLIS_BUILD_NATIVE must be auto, 0 or 1")
flags = (["/O2", "/std:c++17", "/fp:strict"] if sys.platform == "win32"
         else ["-O3", "-std=c++17", "-ffp-contract=off"])
extensions = [] if mode == "0" else [
    setuptools.Extension(f"trellis._{name}", [f"native/{name}.cpp"], language="c++",
                         depends=["native/doubles.hpp"], optional=mode == "auto", extra_compile_args=flags)
    for name in ("crr", "adi")
]

with open("README.md", "r") as fh:
    long_description = fh.read()

setuptools.setup(
    name="trellis",
    version="0.1.0",
    author="Steve Yang",
    author_email="steveya@gmail.com",
    description="AI-augmented quantitative pricing library",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/steveya/trellis",
    license="http://www.apache.org/licenses/LICENSE-2.0",
    packages=setuptools.find_packages(),
    ext_modules=extensions,
    include_package_data=True,
    python_requires=">=3.10",
    install_requires=[
        "numpy>=1.24",
        "autograd>=1.7",
        "PyYAML>=6.0",
        "scipy>=1.10",
    ],
    extras_require={
        "test": ["hypothesis>=6.0", "pytest", "pytest-cov"],
        "develop": ["hypothesis>=6.0", "wheel", "pytest", "pytest-cov"],
    },
    classifiers=[
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Programming Language :: Python :: 3.13",
        "Operating System :: OS Independent",
    ],
)
