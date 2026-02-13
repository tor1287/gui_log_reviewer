@echo off
set FG_ROOT=E:\Program Files\FlightGear 2018.3.2\data
set HOST=localhost
set PORT_IN=5501
set PORT_OUT=5500
set PROTOCOL=inject-v1

echo Starting FlightGear with frozen FDM...
echo Input port: %PORT_IN%
echo Output port: %PORT_OUT%
echo.

fgfs ^
--fg-root="%FG_ROOT%" ^
--generic=socket,in,10,%HOST%,%PORT_IN%,udp,%PROTOCOL% ^
--generic=socket,out,10,%HOST%,%PORT_OUT%,udp,%PROTOCOL% ^
--aircraft=rocket-model1 ^
--disable-terrasync ^
--airport=VTBD ^
--timeofday=noon ^
--fdm=null

pause