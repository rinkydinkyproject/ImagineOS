Name:           kuvahaus
Version:        0.4.%(date +%Y%m%d.%H%M)
Release:        1%{?dist}
Summary:        Unified clean-room RAW, film, geometry, and creative FX photography suite

License:        GPL-3.0-or-later
URL:            https://kuvahaus.org
Source0:        %{name}-%{version}.tar.gz

BuildRequires:  cmake >= 3.24
BuildRequires:  ninja-build
BuildRequires:  gcc-c++
BuildRequires:  pkgconfig(Qt6Quick)
BuildRequires:  pkgconfig(Qt6QuickControls2)
BuildRequires:  pkgconfig(Qt6Svg)
BuildRequires:  pkgconfig(libraw_r)
BuildRequires:  pkgconfig(lensfun)
BuildRequires:  pkgconfig(exiv2)
BuildRequires:  pkgconfig(lcms2)
BuildRequires:  pkgconfig(fftw3f)
BuildRequires:  pkgconfig(libtiff-4)
BuildRequires:  pkgconfig(libpng)
BuildRequires:  pkgconfig(libjpeg)
BuildRequires:  pkgconfig(libwebp)
BuildRequires:  pkgconfig(sqlite3)

%description
KuvaHaus is a clean-room unified photography suite combining RAW sensor
pre-processing, non-destructive photo development, analog film emulation,
perspective and volume geometry correction, and modular creative FX in a single
adaptive application.

%prep
%autosetup

%build
%cmake -G Ninja -DCMAKE_BUILD_TYPE=Release -DPH_BUILD_TESTS=OFF
%cmake_build

%install
%cmake_install

%files
%license LICENSE
%{_bindir}/kuvahaus
%{_bindir}/kuvahaus-cli
%{_datadir}/applications/org.kuvahaus.KuvaHaus.desktop
%{_datadir}/metainfo/org.kuvahaus.KuvaHaus.metainfo.xml
%{_datadir}/icons/hicolor/scalable/apps/org.kuvahaus.KuvaHaus.svg
