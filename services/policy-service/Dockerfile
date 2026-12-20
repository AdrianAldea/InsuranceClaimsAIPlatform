# Image for the .NET policy service. Build from services/policy-service:
#   docker build -t policy-service services/policy-service
FROM mcr.microsoft.com/dotnet/sdk:10.0 AS build
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
WORKDIR /src
COPY src/PolicyService/PolicyService.csproj src/PolicyService/
RUN dotnet restore src/PolicyService/PolicyService.csproj
COPY src/ src/
RUN dotnet publish src/PolicyService/PolicyService.csproj -c Release -o /app --no-restore

FROM mcr.microsoft.com/dotnet/aspnet:10.0
WORKDIR /app
COPY --from=build /app .
# The base image already defines a non-root user called "app".
USER app
ENV ASPNETCORE_URLS=http://+:8080
EXPOSE 8080
ENTRYPOINT ["dotnet", "PolicyService.dll"]
