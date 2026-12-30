FROM mcr.microsoft.com/dotnet/sdk:10.0.405@sha256:20ea3ff66cb468380b277c332b64cf816a385e44179a11f43fbd9385de4b0f60 AS build
WORKDIR /src
COPY global.json ./
COPY shared/Contracts/*.csproj shared/Contracts/packages.lock.json shared/Contracts/
COPY services/Ingestion/*.csproj services/Ingestion/packages.lock.json services/Ingestion/
WORKDIR /src/services/Ingestion
RUN dotnet restore --locked-mode
COPY services/Ingestion/ ./
COPY shared/Contracts/ /src/shared/Contracts/
COPY contracts/test-event.v1.schema.json /src/contracts/
RUN dotnet publish -c Release -o /app --no-restore

FROM mcr.microsoft.com/dotnet/aspnet:10.0.16@sha256:482bca7e7729e4a3231f67968b91a9ae167943e8d9f1c9b3e8f4ec0216c3afeb AS runtime
WORKDIR /app
COPY --from=build /app .
USER $APP_UID
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
    CMD bash -ec 'exec 3<>/dev/tcp/127.0.0.1/8080; printf "GET /health HTTP/1.0\r\nHost: localhost\r\n\r\n" >&3; grep -q "^HTTP/1.1 200 " <&3'
ENTRYPOINT ["dotnet", "Ingestion.dll"]
